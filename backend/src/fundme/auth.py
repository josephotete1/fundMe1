"""Account and device authorization for the local application.

Production deployment remains gated by Settings. Verification codes are sent via
the configured email/SMS adapter. Automated fixtures may use isolated test codes.
"""

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from uuid import uuid4

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from fundme.config import Settings
from fundme.database import Connection, Database
from fundme.domain import DomainError, Recipient, normalize_phone_number
from fundme.email_delivery import normalize_email, send_verification
from fundme.service import WalletService, timestamp


@dataclass(frozen=True)
class Principal:
    account_id: str
    device_id: str
    name: str
    phone_number: str
    token_hash: str


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# Bind the approval to the request key and recipient details so an edited batch needs new
# approval.
def batch_fingerprint(key: str, recipients: list[Recipient]) -> str:
    normalized = [item.normalized() for item in recipients]
    payload = [
        {
            "phone_number": item.phone_number,
            "name": item.name,
            "network": item.network,
            "amount_minor": item.amount_minor,
        }
        for item in normalized
    ]
    return token_hash(
        json.dumps({"key": key, "recipients": payload}, sort_keys=True, separators=(",", ":"))
    )


class AuthService:
    def __init__(self, database: Database, settings: Settings):
        self.database = database
        self.settings = settings
        self.passwords = PasswordHasher()

    def _digest(self, value: str) -> str:
        return hmac.new(
            self.settings.auth_secret.encode(), value.encode(), hashlib.sha256
        ).hexdigest()

    # Store attempts in the database so restarting the API cannot reset a user's limit.
    def _rate_limit(self, subject: str, maximum: int, seconds: int) -> None:
        now, subject = int(time.time()), self._digest(subject)
        blocked = False
        with self.database.transaction(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM auth_limits WHERE subject = ?", (subject,)
            ).fetchone()
            if not row or row["window_start"] + seconds <= now:
                connection.execute(
                    "INSERT INTO auth_limits VALUES (?, ?, 1) ON CONFLICT(subject) "
                    "DO UPDATE SET window_start=excluded.window_start, attempts=1",
                    (subject, now),
                )
            elif row["attempts"] >= maximum:
                blocked = True
            else:
                connection.execute(
                    "UPDATE auth_limits SET attempts = attempts + 1 WHERE subject = ?", (subject,)
                )
        if blocked:
            raise DomainError(
                "rate_limited",
                "Too many attempts. Please try again later.",
                429,
                {"retry_after_seconds": seconds},
            )

    # Save an expiring challenge before sending the message. A delivery failure consumes the
    # challenge.
    def request_code(
        self, phone: str, purpose: str, ip: str, *, email: str = "", locale: str = "en-NG"
    ) -> dict:
        self._rate_limit(f"otp:ip:{ip}", 20, 3600)
        email = normalize_email(email) if email else ""
        channel = "email" if email else "sms"
        if email:
            self._rate_limit(f"otp:email:{email}", 5, 600)
            # The phone is contact information during email registration. For
            # sign-in/recovery it comes only from the verified email's account.
            phone = normalize_phone_number(phone) if purpose == "register" else ""
        else:
            phone = normalize_phone_number(phone)
            self._rate_limit(f"otp:phone:{phone}", 5, 600)
        configured = self.settings.email_provider if email else self.settings.termii_api_key
        if not configured and not self.settings.demo_enabled and not self.settings.test_otp:
            raise DomainError(
                f"{channel}_unavailable",
                "Email verification is not configured for this installation."
                if email
                else "SMS verification is not configured for this installation.",
                503,
            )
        code = self.settings.test_otp or f"{secrets.randbelow(1_000_000):06d}"
        challenge = str(uuid4())
        deliver = True
        with self.database.transaction(write=True) as connection:
            if email:
                if purpose != "register":
                    account = connection.execute(
                        "SELECT phone_number FROM accounts WHERE lower(email)=? "
                        "AND email_verified_at IS NOT NULL",
                        (email,),
                    ).fetchone()
                    phone = account["phone_number"] if account else ""
                    deliver = bool(account)
                connection.execute(
                    "UPDATE otp_challenges SET consumed=1 WHERE email=? AND purpose=?",
                    (email, purpose),
                )
            else:
                connection.execute(
                    "UPDATE otp_challenges SET consumed=1 WHERE phone_number=? AND purpose=? "
                    "AND email IS NULL",
                    (phone, purpose),
                )
            connection.execute(
                "INSERT INTO otp_challenges "
                "(id, phone_number, purpose, code_hash, expires_at, email, consumed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    challenge,
                    phone,
                    purpose,
                    self._digest(f"{challenge}:{code}"),
                    int(time.time()) + 300,
                    email or None,
                    0 if deliver else 1,
                ),
            )
        delivery = "test" if self.settings.test_otp else channel if configured else "terminal"
        result = {
            "challenge_id": challenge,
            "expires_in": 300,
            "delivery": delivery,
            "channel": channel,
        }
        # Unknown email addresses receive the same response without sending a
        # message or leaving a code that could authorize a subsequently created account.
        if not deliver:
            return result
        try:
            if self.settings.test_otp:
                pass
            elif email and self.settings.email_provider:
                send_verification(self.settings, email, code, challenge, locale)
            elif not email and self.settings.termii_api_key:
                response = httpx.post(
                    f"{self.settings.termii_base_url.rstrip('/')}/api/sms/send",
                    timeout=12,
                    json={
                        "api_key": self.settings.termii_api_key,
                        "to": phone.lstrip("+"),
                        "from": self.settings.termii_sender,
                        "type": "plain",
                        "channel": "generic",
                        "sms": f"Your fundMe verification code is {code}. "
                        "It expires in 5 minutes. Do not share it.",
                    },
                )
                response.raise_for_status()
                accepted = response.json()
                if (
                    not isinstance(accepted, dict)
                    or not isinstance(accepted.get("message_id"), str)
                    or not accepted["message_id"].strip()
                ):
                    raise ValueError("SMS not accepted")
            else:
                print(f"fundMe local {channel} verification ({challenge}): {code}", flush=True)
        except (httpx.HTTPError, ValueError):
            with self.database.transaction(write=True) as connection:
                connection.execute(
                    "UPDATE otp_challenges SET consumed = 1 WHERE id = ?", (challenge,)
                )
            raise DomainError(
                f"{channel}_unavailable",
                "The verification code could not be sent. Please try again.",
                503,
            ) from None
        return result

    # Registration, sign-in and recovery finish here. Account, device and session changes commit
    # together.
    def finish(
        self,
        *,
        challenge_id: str,
        code: str,
        pin: str,
        name: str,
        device_id: str,
        device_name: str,
        replace_device: bool,
        recovery_code: str = "",
        remember_device: bool = True,
        rotate_recovery_code: bool = False,
    ) -> dict:
        now, failure, recovery = int(time.time()), None, None
        account_id, token = "", ""
        with self.database.transaction(write=True) as connection:
            challenge = connection.execute(
                "SELECT * FROM otp_challenges WHERE id = ?", (challenge_id,)
            ).fetchone()
            if (
                not challenge
                or challenge["consumed"]
                or challenge["expires_at"] <= now
                or challenge["attempts"] >= 5
            ):
                failure = DomainError("code_expired", "Request a new verification code.", 401)
            else:
                connection.execute(
                    "UPDATE otp_challenges SET attempts = attempts + 1 WHERE id = ?",
                    (challenge_id,),
                )
                if not hmac.compare_digest(
                    challenge["code_hash"], self._digest(f"{challenge_id}:{code}")
                ):
                    failure = DomainError(
                        "invalid_code", "That verification code is incorrect.", 401
                    )
                else:
                    purpose = challenge["purpose"]
                    if challenge["email"]:
                        account = connection.execute(
                            "SELECT * FROM accounts WHERE lower(email)=?",
                            (challenge["email"],),
                        ).fetchone()
                        if (
                            purpose != "register"
                            and account
                            and (
                                not account["email_verified_at"]
                                or account["phone_number"] != challenge["phone_number"]
                            )
                        ):
                            account = None
                    else:
                        account = connection.execute(
                            "SELECT * FROM accounts WHERE phone_number=?",
                            (challenge["phone_number"],),
                        ).fetchone()
                    phone_taken = (
                        purpose == "register"
                        and connection.execute(
                            "SELECT id FROM accounts WHERE phone_number=?",
                            (challenge["phone_number"],),
                        ).fetchone()
                    )
                    # A new registration cannot claim an existing account by reusing its email
                    # address or contact number.
                    if purpose == "register" and (account or phone_taken):
                        failure = DomainError(
                            "account_exists",
                            "An account already uses this email address or phone number. "
                            "Sign in instead.",
                            409,
                        )
                    elif purpose != "register" and not account:
                        failure = DomainError(
                            "account_not_found",
                            "Create an account before signing in.",
                            404,
                        )
                    elif (
                        account
                        and purpose == "signin"
                        and (pin_error := self._pin_error(connection, account["id"], pin))
                    ):
                        failure = pin_error
                    elif (
                        account
                        and purpose == "recover"
                        and not self._matches(account["recovery_hash"], recovery_code)
                    ):
                        failure = DomainError(
                            "invalid_recovery", "The recovery code is incorrect.", 401
                        )
                    elif (
                        account and account["active_device_id"] != device_id and not replace_device
                    ):
                        failure = DomainError(
                            "device_replacement_required",
                            "Signing in here will sign out your other device. Confirm to continue.",
                            409,
                        )
                    elif not account and not name.strip():
                        failure = DomainError(
                            "invalid_name", "Enter your name to create an account."
                        )
                    else:
                        account_id = account["id"] if account else str(uuid4())
                        if not account:
                            recovery = secrets.token_hex(16).upper()
                            created_at = timestamp()
                            connection.execute(
                                "INSERT INTO accounts (id, phone_number, name, pin_hash, "
                                "recovery_hash, active_device_id, created_at, email, "
                                "email_verified_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (
                                    account_id,
                                    challenge["phone_number"],
                                    name.strip(),
                                    self.passwords.hash(pin),
                                    self.passwords.hash(recovery),
                                    device_id,
                                    created_at,
                                    challenge["email"],
                                    created_at if challenge["email"] else None,
                                ),
                            )
                            WalletService.initialize_wallet(
                                connection,
                                account_id,
                                test_funds=self.settings.demo_enabled,
                                provider_mode=self.settings.provider_mode
                                if (
                                    self.settings.payment_provider or self.settings.airtime_provider
                                )
                                else "live",
                            )
                        # Replace the stored PIN and recovery code before issuing a new session.
                        elif purpose == "recover":
                            recovery = secrets.token_hex(16).upper()
                            connection.execute(
                                "UPDATE accounts SET pin_hash = ?, recovery_hash = ? WHERE id = ?",
                                (
                                    self.passwords.hash(pin),
                                    self.passwords.hash(recovery),
                                    account_id,
                                ),
                            )
                            connection.execute(
                                "DELETE FROM auth_limits WHERE subject=?",
                                (self._digest(f"pin:{account_id}"),),
                            )
                        elif purpose == "signin" and rotate_recovery_code:
                            recovery = secrets.token_hex(16).upper()
                            connection.execute(
                                "UPDATE accounts SET recovery_hash = ? WHERE id = ?",
                                (self.passwords.hash(recovery), account_id),
                            )
                        connection.execute(
                            "UPDATE devices SET revoked_at = ? WHERE account_id = ?",
                            (timestamp(), account_id),
                        )
                        connection.execute(
                            "UPDATE sessions SET revoked_at = ? WHERE account_id = ?",
                            (timestamp(), account_id),
                        )
                        connection.execute(
                            "UPDATE biometric_keys SET revoked_at=? WHERE account_id=?",
                            (timestamp(), account_id),
                        )
                        connection.execute(
                            "UPDATE biometric_challenges SET consumed=1 WHERE account_id=?",
                            (account_id,),
                        )
                        connection.execute(
                            "UPDATE push_tokens SET revoked_at=? WHERE account_id=?",
                            (timestamp(), account_id),
                        )
                        connection.execute(
                            "UPDATE accounts SET active_device_id = ? WHERE id = ?",
                            (device_id, account_id),
                        )
                        connection.execute(
                            "INSERT INTO devices VALUES (?, ?, ?, ?, NULL) "
                            "ON CONFLICT(account_id, device_id) DO UPDATE SET name=excluded.name, "
                            "authorized_at=excluded.authorized_at, revoked_at=NULL",
                            (account_id, device_id, device_name, timestamp()),
                        )
                        token = secrets.token_urlsafe(32)
                        connection.execute(
                            "INSERT INTO sessions VALUES (?, ?, ?, ?, NULL)",
                            (
                                token_hash(token),
                                account_id,
                                device_id,
                                now + (7 * 86400 if remember_device else 12 * 3600),
                            ),
                        )
                        connection.execute(
                            "UPDATE otp_challenges SET consumed = 1 WHERE id = ?", (challenge_id,)
                        )
        if failure:
            raise failure
        principal = self.authenticate(token)
        return {"token": token, "account": self.profile(principal), "recovery_code": recovery}

    def _matches(self, digest: str, value: str) -> bool:
        try:
            return self.passwords.verify(digest, value)
        except VerificationError:
            return False

    def authenticate(self, token: str) -> Principal:
        with self.database.transaction() as connection:
            row = connection.execute(
                """SELECT a.*, s.token_hash, s.device_id FROM sessions s
                JOIN accounts a ON a.id=s.account_id
                JOIN devices d ON d.account_id=a.id AND d.device_id=s.device_id
                WHERE s.token_hash=? AND s.revoked_at IS NULL AND d.revoked_at IS NULL
                AND s.expires_at > ? AND a.active_device_id=s.device_id""",
                (token_hash(token), int(time.time())),
            ).fetchone()
        if not row:
            raise DomainError("authentication_required", "Sign in to continue.", 401)
        return Principal(
            row["id"], row["device_id"], row["name"], row["phone_number"], row["token_hash"]
        )

    def profile(self, principal: Principal) -> dict:
        with self.database.transaction() as connection:
            account = connection.execute(
                "SELECT email FROM accounts WHERE id=?", (principal.account_id,)
            ).fetchone()
            enrolled = connection.execute(
                (
                    "SELECT key_id FROM biometric_keys WHERE account_id=? AND device_id=? AND "
                    "revoked_at IS NULL"
                ),
                (principal.account_id, principal.device_id),
            ).fetchone()
        return {
            "id": principal.account_id,
            "name": principal.name,
            "phone_number": principal.phone_number,
            "email": account["email"],
            "device_id": principal.device_id,
            "is_test_wallet": WalletService(self.database).wallet(principal.account_id)["is_demo"],
            "biometrics_available": self.settings.biometrics_enabled,
            "biometrics_enrolled": bool(enrolled),
        }

    def verify_pin(self, principal: Principal, pin: str) -> None:
        with self.database.transaction(write=True) as connection:
            self.assert_active(connection, principal)
            failure = self._pin_error(connection, principal.account_id, pin)
        if failure:
            raise failure

    def _pin_error(self, connection: Connection, account_id: str, pin: str):
        """Return failures so the caller commits the attempt counter before raising."""
        key, now = self._digest(f"pin:{account_id}"), int(time.time())
        limit = connection.execute("SELECT * FROM auth_limits WHERE subject = ?", (key,)).fetchone()
        if limit and limit["window_start"] + 300 > now and limit["attempts"] >= 5:
            return DomainError(
                "pin_locked", "Too many incorrect PIN attempts. Try again in five minutes.", 429
            )
        row = connection.execute(
            "SELECT pin_hash FROM accounts WHERE id=?", (account_id,)
        ).fetchone()
        if not row or not self._matches(row["pin_hash"], pin):
            if not limit or limit["window_start"] + 300 <= now:
                connection.execute(
                    "INSERT INTO auth_limits VALUES (?, ?, 1) ON CONFLICT(subject) "
                    "DO UPDATE SET window_start=excluded.window_start, attempts=1",
                    (key, now),
                )
            else:
                connection.execute(
                    "UPDATE auth_limits SET attempts=attempts+1 WHERE subject=?", (key,)
                )
            return DomainError("invalid_pin", "The PIN is incorrect.", 403)
        connection.execute("DELETE FROM auth_limits WHERE subject=?", (key,))
        return None

    def confirm_batch(
        self, principal: Principal, pin: str, key: str, recipients: list[Recipient]
    ) -> str:
        self.verify_pin(principal, pin)
        proof = secrets.token_urlsafe(32)
        with self.database.transaction(write=True) as connection:
            self.assert_active(connection, principal)
            connection.execute(
                "INSERT INTO confirmations VALUES (?, ?, ?, ?, ?, 0)",
                (
                    token_hash(proof),
                    principal.account_id,
                    principal.device_id,
                    batch_fingerprint(key, recipients),
                    int(time.time()) + 120,
                ),
            )
        return proof

    # Match the short-lived confirmation to the account, device, key and recipients before
    # spending.
    def consume_confirmation(
        self,
        connection: Connection,
        principal: Principal,
        proof: str,
        key: str,
        recipients: list[Recipient],
    ) -> None:
        self.assert_active(connection, principal)
        row = connection.execute(
            "SELECT * FROM confirmations WHERE token_hash=?", (token_hash(proof),)
        ).fetchone()
        if (
            not row
            or row["account_id"] != principal.account_id
            or row["device_id"] != principal.device_id
            or row["consumed"]
            or row["expires_at"] <= int(time.time())
            or row["request_hash"] != batch_fingerprint(key, recipients)
        ):
            raise DomainError(
                "confirmation_required", "Confirm this batch with your PIN again.", 403
            )
        connection.execute(
            "UPDATE confirmations SET consumed=1 WHERE token_hash=?", (token_hash(proof),)
        )

    @staticmethod
    def assert_active(connection: Connection, principal: Principal) -> None:
        active = connection.execute(
            "SELECT active_device_id FROM accounts WHERE id=?", (principal.account_id,)
        ).fetchone()
        session = connection.execute(
            "SELECT revoked_at, expires_at FROM sessions WHERE token_hash=?",
            (principal.token_hash,),
        ).fetchone()
        if (
            not active
            or active[0] != principal.device_id
            or not session
            or session[0]
            or session[1] <= int(time.time())
        ):
            raise DomainError(
                "authentication_required", "This device is no longer authorized.", 401
            )

    def logout(self, principal: Principal) -> None:
        with self.database.transaction(write=True) as connection:
            connection.execute(
                "UPDATE sessions SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), principal.account_id, principal.device_id),
            )
            connection.execute(
                "UPDATE biometric_keys SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), principal.account_id, principal.device_id),
            )
            connection.execute(
                "UPDATE push_tokens SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), principal.account_id, principal.device_id),
            )

    def devices(self, principal: Principal) -> list[dict]:
        with self.database.transaction() as connection:
            return [
                {**dict(row), "current": row["device_id"] == principal.device_id}
                for row in connection.execute(
                    "SELECT device_id, name, authorized_at, revoked_at FROM devices "
                    "WHERE account_id=? ORDER BY authorized_at DESC",
                    (principal.account_id,),
                )
            ]

    def revoke(self, principal: Principal, device_id: str, pin: str) -> None:
        self.verify_pin(principal, pin)
        with self.database.transaction(write=True) as connection:
            self.assert_active(connection, principal)
            connection.execute(
                "UPDATE devices SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), principal.account_id, device_id),
            )
            connection.execute(
                "UPDATE sessions SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), principal.account_id, device_id),
            )
            connection.execute(
                "UPDATE biometric_keys SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), principal.account_id, device_id),
            )
            connection.execute(
                "UPDATE biometric_challenges SET consumed=1 WHERE account_id=? AND device_id=?",
                (principal.account_id, device_id),
            )
            connection.execute(
                "UPDATE push_tokens SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), principal.account_id, device_id),
            )
