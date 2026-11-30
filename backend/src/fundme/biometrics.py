"""Verify device signatures before issuing a server batch confirmation.

The Android app signs this challenge using a per-use authenticated Keystore key.
The server never accepts a client boolean claiming biometric success.
"""

import base64
import secrets
import time
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from fundme.auth import AuthService, Principal, batch_fingerprint, token_hash
from fundme.domain import DomainError, Recipient
from fundme.service import timestamp


class BiometricService:
    def __init__(self, auth: AuthService):
        self.auth, self.database = auth, auth.database

    def available(self):
        if not self.auth.settings.biometrics_enabled:
            raise DomainError(
                "biometrics_unavailable", "Biometric confirmation is unavailable.", 503
            )

    # Record the device's public signing key after validating the user's PIN.
    def enroll(self, user: Principal, pin: str, public_key: str) -> dict:
        self.available()
        self.auth.verify_pin(user, pin)
        try:
            key = serialization.load_der_public_key(base64.b64decode(public_key, validate=True))
            if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(
                key.curve, ec.SECP256R1
            ):
                raise ValueError
        except (ValueError, TypeError):
            raise DomainError("invalid_device_key", "The device key is invalid.") from None
        pem = key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode()
        identity = token_hash(pem)
        with self.database.transaction(write=True) as connection:
            self.auth.assert_active(connection, user)
            connection.execute(
                "INSERT INTO biometric_keys VALUES (?, ?, ?, ?, ?, NULL) "
                "ON CONFLICT(account_id, device_id) DO UPDATE SET key_id=excluded.key_id, "
                "public_key_pem=excluded.public_key_pem, enrolled_at=excluded.enrolled_at, "
                "revoked_at=NULL",
                (user.account_id, user.device_id, identity, pem, timestamp()),
            )
            connection.execute(
                "UPDATE biometric_challenges SET consumed=1 WHERE account_id=?", (user.account_id,)
            )
        return {"key_id": identity, "enabled": True}

    def revoke(self, user: Principal, pin: str) -> dict:
        self.auth.verify_pin(user, pin)
        with self.database.transaction(write=True) as connection:
            self.auth.assert_active(connection, user)
            connection.execute(
                "UPDATE biometric_keys SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), user.account_id, user.device_id),
            )
            connection.execute(
                "UPDATE biometric_challenges SET consumed=1 WHERE account_id=? AND device_id=?",
                (user.account_id, user.device_id),
            )
        return {"enabled": False}

    # Build a short-lived message the enrolled device must sign to approve this particular
    # batch.
    def challenge(self, user: Principal, key: str, recipients: list[Recipient]) -> dict:
        self.available()
        self.auth._rate_limit(f"biometric-challenge:{user.account_id}", 30, 60)
        fingerprint = batch_fingerprint(key, recipients)
        with self.database.transaction(write=True) as connection:
            self.auth.assert_active(connection, user)
            enrolled = connection.execute(
                (
                    "SELECT key_id FROM biometric_keys WHERE account_id=? AND device_id=? AND "
                    "revoked_at IS NULL"
                ),
                (user.account_id, user.device_id),
            ).fetchone()
            if not enrolled:
                raise DomainError(
                    "biometrics_not_enrolled", "Enable biometrics on this device first.", 403
                )
            identity, expires = str(uuid4()), int(time.time()) + 120
            payload = "\n".join(
                [
                    "fundme-confirm-v1",
                    identity,
                    user.account_id,
                    user.device_id,
                    user.token_hash,
                    fingerprint,
                    secrets.token_urlsafe(32),
                    str(expires),
                ]
            )
            connection.execute(
                "INSERT INTO biometric_challenges VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                (
                    identity,
                    user.account_id,
                    user.device_id,
                    enrolled[0],
                    fingerprint,
                    payload,
                    expires,
                ),
            )
        return {"challenge_id": identity, "payload": payload, "expires_in": 120}

    # Verify the signature before consuming the challenge and issuing purchase approval.
    def confirm(
        self,
        user: Principal,
        challenge_id: str,
        signature: str,
        key: str,
        recipients: list[Recipient],
    ) -> dict:
        self.available()
        self.auth._rate_limit(f"biometric-confirm:{user.account_id}", 15, 60)
        failure, proof = None, None
        with self.database.transaction(write=True) as connection:
            self.auth.assert_active(connection, user)
            row = connection.execute(
                "SELECT c.*, k.public_key_pem, k.revoked_at, k.key_id AS current_key FROM "
                "biometric_challenges c "
                "JOIN biometric_keys k ON k.account_id=c.account_id AND "
                "k.device_id=c.device_id WHERE c.id=?",
                (challenge_id,),
            ).fetchone()
            if (
                not row
                or row["account_id"] != user.account_id
                or row["device_id"] != user.device_id
                or row["consumed"]
                or row["expires_at"] <= int(time.time())
                or row["revoked_at"]
                or row["key_id"] != row["current_key"]
                or row["request_hash"] != batch_fingerprint(key, recipients)
                or row["payload"].split("\n")[4] != user.token_hash
            ):
                raise DomainError("biometric_challenge_expired", "Confirm this batch again.", 403)
            # Consume even an invalid signature, making every nonce single-use.
            connection.execute(
                "UPDATE biometric_challenges SET consumed=1 WHERE id=?", (challenge_id,)
            )
            try:
                public = serialization.load_pem_public_key(row["public_key_pem"].encode())
                public.verify(
                    base64.b64decode(signature, validate=True),
                    row["payload"].encode(),
                    ec.ECDSA(hashes.SHA256()),
                )
            except (InvalidSignature, ValueError, TypeError):
                failure = DomainError(
                    "invalid_biometric_signature",
                    "Device confirmation failed. Use your PIN or try again.",
                    403,
                )
            else:
                proof = secrets.token_urlsafe(32)
                connection.execute(
                    "INSERT INTO confirmations VALUES (?, ?, ?, ?, ?, 0)",
                    (
                        token_hash(proof),
                        user.account_id,
                        user.device_id,
                        row["request_hash"],
                        int(time.time()) + 120,
                    ),
                )
        if failure:
            raise failure
        return {"confirmation_token": proof, "expires_in": 120}
