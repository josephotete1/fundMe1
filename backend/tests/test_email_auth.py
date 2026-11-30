import re
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from fundme.api import create_app
from fundme.auth import AuthService
from fundme.config import Settings
from fundme.database import Database
from fundme.domain import DomainError
from fundme.service import WalletService

EMAIL, PHONE, PIN, OTP = "ada@example.com", "08031234567", "583196", "246810"


# Intercept delivery transports so exercising sign-in and recovery cannot contact real
# mailboxes.
@pytest.fixture(autouse=True)
def no_external_delivery(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("Email tests must never contact a real provider")

    monkeypatch.setattr("fundme.email_delivery.httpx.post", unexpected)
    monkeypatch.setattr("fundme.email_delivery.smtplib.SMTP", unexpected)
    monkeypatch.setattr("fundme.email_delivery.smtplib.SMTP_SSL", unexpected)


@pytest.fixture
def email_auth(production_database):
    return AuthService(production_database, Settings(environment="test", test_otp=OTP))


def request(auth, *, email=EMAIL, purpose="register", phone=PHONE, ip="127.0.0.1"):
    return auth.request_code(phone, purpose, ip, email=email)


def finish(auth, challenge, **changes):
    return auth.finish(
        **{
            "challenge_id": challenge["challenge_id"],
            "code": OTP,
            "pin": PIN,
            "name": "Ada",
            "device_id": "email_device_123456",
            "device_name": "Browser",
            "replace_device": False,
            **changes,
        }
    )


def test_email_registration_is_atomic_and_creates_a_zero_wallet(email_auth, monkeypatch):
    auth = email_auth
    challenge = request(auth, email="  Ada@Example.COM  ")
    assert challenge["channel"] == "email"
    assert "code" not in challenge
    with auth.database.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM wallets").fetchone()[0] == 0
        assert connection.execute("SELECT code_hash FROM otp_challenges").fetchone()[0] != OTP
    initialize = WalletService.initialize_wallet

    def fail(*args, **kwargs):
        initialize(*args, **kwargs)
        raise DomainError("storage_unavailable", "Please try again.", 503)

    with monkeypatch.context() as patch:
        patch.setattr(WalletService, "initialize_wallet", staticmethod(fail))
        with pytest.raises(DomainError, match="try again"):
            finish(auth, challenge)
    with auth.database.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM wallets").fetchone()[0] == 0
        assert connection.execute("SELECT consumed FROM otp_challenges").fetchone()[0] == 0
    result = finish(auth, challenge)
    assert result["account"]["email"] == EMAIL
    wallet = WalletService(auth.database).wallet(result["account"]["id"])
    assert wallet["balance_minor"] == wallet["available_minor"] == 0
    assert wallet["provider_mode"] == "live"
    assert not wallet["is_demo"]
    with auth.database.transaction() as connection:
        row = connection.execute("SELECT * FROM accounts").fetchone()
        assert row["email_verified_at"] == row["created_at"]
        assert row["email"] == EMAIL
        assert row["pin_hash"].startswith("$argon2id$")
        assert row["recovery_hash"] != result["recovery_code"]
        assert connection.execute("SELECT COUNT(*) FROM ledger_entries").fetchone()[0] == 0


def test_email_or_phone_collision_cannot_attach_an_identity(email_auth):
    auth = email_auth
    original = finish(auth, request(auth))
    for email, phone in (("other@example.com", PHONE), ("ADA@EXAMPLE.COM", "08041234567")):
        with pytest.raises(DomainError) as error:
            finish(auth, request(auth, email=email, phone=phone))
        assert error.value.code == "account_exists"
    # Supplying somebody else's phone cannot recover their account through an
    # unrelated email, even when the fixed code is known in this isolated test.
    unknown = request(auth, email="other@example.com", purpose="recover")
    with pytest.raises(DomainError) as error:
        finish(auth, unknown, recovery_code=original["recovery_code"], replace_device=True)
    assert error.value.code == "code_expired"
    with auth.database.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
        assert connection.execute("SELECT email FROM accounts").fetchone()[0] == EMAIL
    assert auth.authenticate(original["token"])


def test_phone_only_account_cannot_be_claimed_by_email(email_auth):
    auth = email_auth
    legacy = auth.request_code(PHONE, "register", "127.0.0.1")
    account = finish(auth, legacy)
    assert account["account"]["email"] is None
    with pytest.raises(DomainError) as error:
        finish(auth, request(auth))
    assert error.value.code == "account_exists"
    unknown = request(auth, purpose="signin")
    with pytest.raises(DomainError) as error:
        finish(auth, unknown)
    assert error.value.code == "code_expired"
    assert auth.profile(auth.authenticate(account["token"]))["email"] is None


def test_email_signin_and_recovery_preserve_device_and_pin_controls(email_auth):
    auth = email_auth
    first = finish(auth, request(auth))
    # Sign-in ignores a supplied contact phone and binds to the verified email.
    challenge = request(auth, email="ADA@EXAMPLE.COM", purpose="signin", phone="08099999999")
    with pytest.raises(DomainError) as error:
        finish(auth, challenge, pin="000000", device_id="replacement_device")
    assert error.value.code == "invalid_pin"
    with pytest.raises(DomainError) as error:
        finish(auth, challenge, device_id="replacement_device")
    assert error.value.code == "device_replacement_required"
    signed_in = finish(auth, challenge, device_id="replacement_device", replace_device=True)
    assert signed_in["account"]["id"] == first["account"]["id"]
    with pytest.raises(DomainError):
        auth.authenticate(first["token"])
    recovery = request(auth, purpose="recover", phone="")
    with pytest.raises(DomainError) as error:
        finish(auth, recovery, pin="628397", replace_device=True)
    assert error.value.code == "invalid_recovery"
    recovered = finish(
        auth, recovery, pin="628397", recovery_code=first["recovery_code"], replace_device=True
    )
    assert recovered["account"]["id"] == first["account"]["id"]
    assert recovered["recovery_code"] != first["recovery_code"]
    with pytest.raises(DomainError):
        auth.authenticate(signed_in["token"])
    user = auth.authenticate(recovered["token"])
    with pytest.raises(DomainError) as error:
        auth.verify_pin(user, PIN)
    assert error.value.code == "invalid_pin"
    auth.verify_pin(user, "628397")
    auth.revoke(user, user.device_id, "628397")
    with pytest.raises(DomainError):
        auth.authenticate(recovered["token"])


def test_email_codes_expire_resend_limit_attempts_and_allow_only_one_redemption(email_auth):
    auth = email_auth
    superseded = request(auth)
    current = request(auth)
    with pytest.raises(DomainError) as error:
        finish(auth, superseded)
    assert error.value.code == "code_expired"
    for _ in range(5):
        with pytest.raises(DomainError) as error:
            finish(auth, current, code="000000")
        assert error.value.code == "invalid_code"
    with pytest.raises(DomainError) as error:
        finish(auth, current)
    assert error.value.code == "code_expired"
    expired = request(auth)
    with auth.database.transaction(write=True) as connection:
        connection.execute(
            "UPDATE otp_challenges SET expires_at=0 WHERE id=?", (expired["challenge_id"],)
        )
    with pytest.raises(DomainError) as error:
        finish(auth, expired)
    assert error.value.code == "code_expired"
    valid = request(auth)

    def redeem(_):
        try:
            return finish(auth, valid)
        except DomainError as problem:
            return problem.code

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(redeem, range(3)))
    assert sum(isinstance(result, dict) for result in results) == 1
    assert results.count("code_expired") == 2
    with auth.database.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM wallets").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1


def test_email_and_ip_limits_survive_restarts_and_address_case_changes(email_auth):
    auth = email_auth
    for _ in range(5):
        request(auth)
    restarted = AuthService(auth.database, auth.settings)
    with pytest.raises(DomainError) as error:
        request(restarted, email="ADA@EXAMPLE.COM", purpose="recover")
    assert error.value.code == "rate_limited"
    for index in range(20):
        request(auth, email=f"person{index}@example.com", ip="192.0.2.1", purpose="signin")
    with pytest.raises(DomainError) as error:
        request(restarted, email="different@example.com", ip="192.0.2.1")
    assert error.value.code == "rate_limited"


def delivery_settings():
    return Settings(
        environment="test",
        auth_secret="email-delivery-contract-secret-" * 2,
        email_provider="resend",
        resend_api_key="resend-contract-fixture",
        email_from="fundMe <verify@example.com>",
    )


@pytest.mark.parametrize(
    ("reply", "locale"),
    [
        ("accepted", "en-NG"),
        ("accepted", "fr-NG"),
        ("declined", "en-NG"),
        ("empty_id", "en-NG"),
        ("malformed", "en-NG"),
        ("http_error", "en-NG"),
        ("timeout", "en-NG"),
    ],
)
def test_email_delivery_contract_and_failed_challenge_revocation(
    tmp_path, monkeypatch, capsys, reply, locale
):
    settings = delivery_settings()
    db = Database(tmp_path / "email-delivery.sqlite3")
    db.initialize()
    auth, sent = AuthService(db, settings), []

    def send(url, *, headers, json, timeout):
        assert url == "https://api.resend.com/emails"
        assert headers["Authorization"] == "Bearer " + settings.resend_api_key
        assert headers["Idempotency-Key"].startswith("fundme-verification-")
        assert timeout == 12
        assert json["to"] == [EMAIL]
        assert json["from"] == settings.email_from
        assert (
            "code de vérification" in json["subject"]
            if locale == "fr-NG"
            else ("verification code" in json["subject"])
        )
        sent.append((headers, json))
        if reply == "timeout":
            raise httpx.ReadTimeout("contract timeout")
        return httpx.Response(
            503 if reply == "http_error" else 200,
            json={"id": "accepted-message"}
            if reply == "accepted"
            else {"id": " "}
            if reply == "empty_id"
            else []
            if reply == "malformed"
            else {"message": "not accepted"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr("fundme.email_delivery.httpx.post", send)
    if reply == "accepted":
        result = auth.request_code(PHONE, "register", "127.0.0.1", email=EMAIL, locale=locale)
        assert result["delivery"] == result["channel"] == "email"
        assert set(result) == {"challenge_id", "expires_in", "delivery", "channel"}
    else:
        with pytest.raises(DomainError) as error:
            auth.request_code(PHONE, "register", "127.0.0.1", email=EMAIL, locale=locale)
        assert error.value.code == "email_unavailable"
    assert len(sent) == 1
    headers, message = sent[0]
    code = re.search(r"\b[0-9]{6}\b", message["text"])[0]
    with db.transaction() as connection:
        challenge = connection.execute("SELECT * FROM otp_challenges").fetchone()
        assert headers["Idempotency-Key"] == f"fundme-verification-{challenge['id']}"
        assert challenge["code_hash"] == auth._digest(f"{challenge['id']}:{code}")
        assert challenge["consumed"] == (reply != "accepted")
    logs = capsys.readouterr()
    assert code not in logs.out + logs.err
    assert settings.resend_api_key not in logs.out + logs.err + repr(settings)
    if reply != "accepted":
        with pytest.raises(DomainError) as error:
            finish(auth, {"challenge_id": challenge["id"]}, code=code)
        assert error.value.code == "code_expired"


# Exercise both TLS connection modes and check how the challenge is handled after a refused
# login.
@pytest.mark.parametrize("port,refused", [(465, False), (587, False), (465, True), (587, True)])
def test_smtp_verification_and_rejection(tmp_path, monkeypatch, port, refused):
    settings = replace(
        delivery_settings(),
        email_provider="smtp",
        resend_api_key="",
        smtp_host="smtp.example.com",
        smtp_port=port,
        smtp_username="mailbox@example.com",
        smtp_password="fixture-mail-password",
    )
    server = MagicMock()
    if refused:
        server.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Invalid credentials")
    server.send_message.return_value = {}
    connect = MagicMock(return_value=server)
    monkeypatch.setattr(
        "fundme.email_delivery.smtplib." + ("SMTP_SSL" if port == 465 else "SMTP"), connect
    )
    db = Database(tmp_path / "smtp.sqlite3")
    db.initialize()
    auth = AuthService(db, settings)
    if refused:
        with pytest.raises(DomainError) as error:
            request(auth)
        assert error.value.code == "email_unavailable"
        server.send_message.assert_not_called()
    else:
        assert request(auth)["delivery"] == "email"
        mail = server.send_message.call_args.args[0]
        assert mail["From"] == settings.email_from and mail["To"] == EMAIL
        assert re.search(r"\b[0-9]{6}\b", mail.get_content())
    server.login.assert_called_once_with(settings.smtp_username, settings.smtp_password)
    assert connect.call_args.args == (settings.smtp_host, port)
    if port == 465:
        server.starttls.assert_not_called()
        context = connect.call_args.kwargs["context"]
    else:
        assert server.method_calls[0][0] == "starttls"
        context = server.starttls.call_args.kwargs["context"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert settings.smtp_password not in repr(settings)
    with db.transaction() as connection:
        assert connection.execute("SELECT consumed FROM otp_challenges").fetchone()[0] == refused


def test_unknown_email_sends_nothing_and_cannot_authorize_a_later_account(email_auth, monkeypatch):
    auth = email_auth
    delivery = AuthService(auth.database, delivery_settings())
    unknown = request(delivery, purpose="signin", phone="")
    assert unknown["delivery"] == "email"
    finish(auth, request(auth))
    with pytest.raises(DomainError) as error:
        finish(auth, unknown)
    assert error.value.code == "code_expired"
    sent = []
    monkeypatch.setattr("fundme.auth.send_verification", lambda *args: sent.append(args))
    known = request(delivery, purpose="signin", phone="")
    assert len(sent) == 1
    assert {key: value for key, value in known.items() if key != "challenge_id"} == {
        key: value for key, value in unknown.items() if key != "challenge_id"
    }


def test_email_options_validation_and_no_implicit_sms_fallback(tmp_path):
    settings = replace(delivery_settings(), database_path=tmp_path / "api.sqlite3")
    with TestClient(create_app(settings)) as client:
        assert client.get("/v1/auth/options").json() == {
            "channels": ["email"],
            "default_channel": "email",
        }
        for email in ("not-an-email", "ada@example.com\r\nBcc: user@example.com", "a@b"):
            response = client.post(
                "/v1/auth/request-code",
                json={"email": email, "phone_number": PHONE, "purpose": "register"},
            )
            assert response.json()["error"]["code"] == "invalid_email"
        response = client.post(
            "/v1/auth/request-code", json={"phone_number": PHONE, "purpose": "register"}
        )
        assert response.json()["error"]["code"] == "sms_unavailable"
        assert (
            client.post(
                "/v1/auth/request-code", json={"email": EMAIL, "purpose": "register"}
            ).json()["error"]["code"]
            == "invalid_phone_number"
        )
        assert client.get("/v1/wallet").status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"resend_api_key": ""},
        {"email_from": ""},
        {"email_provider": "unknown"},
        {"auth_secret": Settings.auth_secret},
        {"email_from": "invalid"},
        {"email_from": "fundMe <verify@example.com>\r\nBcc: user@example.com"},
    ],
)
def test_email_configuration_refuses_partial_or_unsafe_credentials(changes):
    with pytest.raises(ValueError):
        replace(delivery_settings(), **changes)
