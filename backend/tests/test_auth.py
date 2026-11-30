from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fundme.api import create_app
from fundme.auth import AuthService, token_hash
from fundme.config import Settings
from fundme.domain import DomainError, Recipient
from fundme.service import WalletService

PIN = "583196"
OTP = "246810"
PHONE = "08012345678"


@pytest.fixture
def accounts(tmp_path):
    app = create_app(
        Settings(
            environment="test",
            demo_enabled=True,
            test_otp=OTP,
            database_path=tmp_path / "accounts.sqlite3",
        )
    )
    with TestClient(app) as client:
        yield client


def challenge(client, phone=PHONE, purpose="register"):
    response = client.post(
        "/v1/auth/request-code", json={"phone_number": phone, "purpose": purpose}
    )
    assert response.status_code == 200, response.text
    assert "code" not in response.json()
    return response.json()["challenge_id"]


def verification(challenge_id, **overrides):
    return {
        "challenge_id": challenge_id,
        "code": OTP,
        "pin": PIN,
        "name": "Ada",
        "device_id": str(uuid4()),
        "device_name": "Android phone",
        **overrides,
    }


def register(client, phone=PHONE):
    response = client.post("/v1/auth/verify-code", json=verification(challenge(client, phone)))
    assert response.status_code == 200, response.text
    return response.json()


def headers(account):
    return {"Authorization": f"Bearer {account['token']}"}


def recipients(amount=50_000):
    return [
        {"name": "Emeka", "phone_number": "08022345678", "network": "MTN", "amount_minor": amount}
    ]


# Obtain approval using the same account, recipients and key that the test will submit.
def confirmation(client, account, key, people=None):
    response = client.post(
        "/v1/auth/confirm-batch",
        headers=headers(account),
        json={"pin": PIN, "idempotency_key": key, "recipients": people or recipients()},
    )
    assert response.status_code == 200, response.text
    return response.json()["confirmation_token"]


def test_existing_batch_is_replayable_after_wallet_networks_are_disabled(accounts):
    account = register(accounts)
    key = "original_recharge_key"
    auth_headers = headers(account)
    payload = {"recipients": recipients()}
    request_headers = {
        **auth_headers,
        "Idempotency-Key": key,
        "X-Confirmation": confirmation(accounts, account, key),
    }
    original = accounts.post("/v1/batches", json=payload, headers=request_headers)
    assert original.status_code == 201
    accounts.app.state.settings = replace(accounts.app.state.settings, demo_enabled=False)
    config = accounts.get("/v1/config", headers=auth_headers).json()
    assert config["available_networks"] == [] and not config["airtime_available"]
    replay = accounts.post("/v1/batches", json=payload, headers=request_headers)
    assert replay.status_code == 200 and replay.json()["id"] == original.json()["id"]
    rejected = accounts.post(
        "/v1/batches",
        json=payload,
        headers={**auth_headers, "Idempotency-Key": "new_recharge_key_2"},
    )
    assert rejected.status_code == 503 and rejected.json()["error"]["code"] == "airtime_unavailable"
    wallet = accounts.get("/v1/wallet", headers=auth_headers).json()
    assert wallet["reserved_minor"] == recipients()[0]["amount_minor"]


def test_accounts_require_authentication_and_store_only_hashed_credentials(accounts):
    assert accounts.get("/v1/wallet").status_code == 401
    result = register(accounts)
    assert len(result["recovery_code"]) == 32
    assert result["account"]["biometrics_available"] is True
    assert (
        accounts.get("/v1/wallet", headers=headers(result)).json()["available_minor"] == 1_000_000
    )
    service = accounts.app.state.auth_service
    with service.database.transaction() as connection:
        account = connection.execute("SELECT * FROM accounts").fetchone()
        assert account["pin_hash"].startswith("$argon2id$")
        assert account["recovery_hash"] != result["recovery_code"]
        assert service.passwords.verify(account["recovery_hash"], result["recovery_code"])
        assert connection.execute("SELECT token_hash FROM sessions").fetchone()[0] == token_hash(
            result["token"]
        )
        assert connection.execute("SELECT code_hash FROM otp_challenges").fetchone()[0] != OTP


def test_registration_rolls_back_account_and_credit_when_wallet_creation_fails(
    accounts, monkeypatch
):
    payload = verification(challenge(accounts))
    database = accounts.app.state.auth_service.database
    tables = ("accounts", "wallets", "ledger_entries", "wallet_preferences", "devices", "sessions")
    with database.transaction() as connection:
        before = [
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables
        ]
    initialize = WalletService.initialize_wallet

    def fail_after_wallet(connection, wallet_id, *, test_funds=False, provider_mode="live"):
        initialize(connection, wallet_id, test_funds=test_funds, provider_mode=provider_mode)
        raise DomainError("storage_unavailable", "Please try again.", 503)

    with monkeypatch.context() as patch:
        patch.setattr(WalletService, "initialize_wallet", staticmethod(fail_after_wallet))
        assert accounts.post("/v1/auth/verify-code", json=payload).status_code == 503
    with database.transaction() as connection:
        after = [
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables
        ]
        assert after == before
        assert (
            connection.execute(
                "SELECT consumed FROM otp_challenges WHERE id=?", (payload["challenge_id"],)
            ).fetchone()[0]
            == 0
        )
    response = accounts.post("/v1/auth/verify-code", json=payload)
    assert response.status_code == 200
    assert (
        accounts.get("/v1/wallet", headers=headers(response.json())).json()["available_minor"]
        == 1_000_000
    )


def test_verification_attempts_expiry_and_replay_are_enforced(accounts, monkeypatch):
    payload = verification(challenge(accounts))
    for _ in range(5):
        assert (
            accounts.post("/v1/auth/verify-code", json={**payload, "code": "000000"}).json()[
                "error"
            ]["code"]
            == "invalid_code"
        )
    assert (
        accounts.post("/v1/auth/verify-code", json=payload).json()["error"]["code"]
        == "code_expired"
    )
    payload = verification(challenge(accounts))
    response = accounts.post("/v1/auth/verify-code", json=payload)
    assert response.status_code == 200
    assert (
        accounts.post("/v1/auth/verify-code", json=payload).json()["error"]["code"]
        == "code_expired"
    )
    expired = verification(challenge(accounts, purpose="signin"))
    with accounts.app.state.auth_service.database.transaction(write=True) as connection:
        connection.execute(
            "UPDATE otp_challenges SET expires_at = 0 WHERE id=?", (expired["challenge_id"],)
        )
    assert (
        accounts.post("/v1/auth/verify-code", json=expired).json()["error"]["code"]
        == "code_expired"
    )


def test_rate_limits_survive_service_restart_and_phone_format_changes(accounts):
    for _ in range(5):
        challenge(accounts)
    accounts.app.state.auth_service = AuthService(
        accounts.app.state.auth_service.database, accounts.app.state.settings
    )
    response = accounts.post(
        "/v1/auth/request-code", json={"phone_number": "+2348012345678", "purpose": "signin"}
    )
    assert response.status_code == 429


def test_pin_attempts_commit_across_unlock_and_signin(accounts, monkeypatch):
    account = register(accounts)
    for _ in range(4):
        assert (
            accounts.post(
                "/v1/auth/unlock", headers=headers(account), json={"pin": "999999"}
            ).status_code
            == 403
        )
    payload = verification(
        challenge(accounts, purpose="signin"),
        device_id=account["account"]["device_id"],
        pin="999999",
    )
    assert accounts.post("/v1/auth/verify-code", json=payload).status_code == 403
    assert (
        accounts.post("/v1/auth/unlock", headers=headers(account), json={"pin": PIN}).json()[
            "error"
        ]["code"]
        == "pin_locked"
    )
    assert (
        accounts.post("/v1/auth/verify-code", json={**payload, "pin": PIN}).json()["error"]["code"]
        == "pin_locked"
    )
    import time

    future = int(time.time()) + 301
    monkeypatch.setattr("fundme.auth.time.time", lambda: future)
    assert (
        accounts.post("/v1/auth/unlock", headers=headers(account), json={"pin": PIN}).status_code
        == 200
    )


def test_device_replacement_and_revocation_invalidate_old_authorization(accounts):
    original = register(accounts)
    service = accounts.app.state.auth_service
    old_principal = service.authenticate(original["token"])
    key = str(uuid4())
    proof = confirmation(accounts, original, key)
    payload = verification(challenge(accounts, purpose="signin"))
    assert (
        accounts.post("/v1/auth/verify-code", json=payload).json()["error"]["code"]
        == "device_replacement_required"
    )
    response = accounts.post("/v1/auth/verify-code", json={**payload, "replace_device": True})
    assert response.status_code == 200
    replacement = response.json()
    assert accounts.get("/v1/wallet", headers=headers(original)).status_code == 401
    assert (
        accounts.get("/v1/wallet", headers=headers(replacement)).json()["available_minor"]
        == 1_000_000
    )
    people = [Recipient(**item) for item in recipients()]
    with pytest.raises(DomainError, match="no longer authorized"):
        accounts.app.state.wallet_service.create_batch(
            original["account"]["id"],
            key,
            people,
            authorize=lambda connection: service.consume_confirmation(
                connection, old_principal, proof, key, people
            ),
        )
    device_id = replacement["account"]["device_id"]
    device_list = accounts.get("/v1/auth/devices", headers=headers(replacement)).json()
    assert sum(device["revoked_at"] is None for device in device_list) == 1
    assert (
        accounts.post(
            f"/v1/auth/devices/{device_id}/revoke", headers=headers(replacement), json={"pin": PIN}
        ).status_code
        == 200
    )
    assert accounts.get("/v1/wallet", headers=headers(replacement)).status_code == 401


def test_recovery_requires_backup_code_and_rotates_secrets(accounts):
    original = register(accounts)
    payload = verification(
        challenge(accounts, purpose="recover"), pin="628397", replace_device=True
    )
    assert (
        accounts.post("/v1/auth/verify-code", json=payload).json()["error"]["code"]
        == "invalid_recovery"
    )
    response = accounts.post(
        "/v1/auth/verify-code", json={**payload, "recovery_code": original["recovery_code"]}
    )
    assert response.status_code == 200
    recovered = response.json()
    assert recovered["recovery_code"] != original["recovery_code"]
    assert recovered["account"]["id"] == original["account"]["id"]
    assert accounts.get("/v1/wallet", headers=headers(original)).status_code == 401
    assert (
        accounts.post("/v1/auth/unlock", headers=headers(recovered), json={"pin": PIN}).status_code
        == 403
    )
    assert (
        accounts.post(
            "/v1/auth/unlock", headers=headers(recovered), json={"pin": "628397"}
        ).status_code
        == 200
    )


def test_replacing_lost_recovery_code_requires_otp_and_existing_pin(accounts):
    original = register(accounts)
    payload = verification(
        challenge(accounts, purpose="signin"),
        device_id=original["account"]["device_id"],
        rotate_recovery_code=True,
    )
    assert (
        accounts.post("/v1/auth/verify-code", json={**payload, "code": "000000"}).status_code == 401
    )
    assert (
        accounts.post("/v1/auth/verify-code", json={**payload, "pin": "000000"}).status_code == 403
    )
    assert accounts.get("/v1/wallet", headers=headers(original)).status_code == 200
    response = accounts.post("/v1/auth/verify-code", json=payload)
    assert response.status_code == 200
    replaced = response.json()
    assert replaced["recovery_code"] and replaced["recovery_code"] != original["recovery_code"]
    assert replaced["account"]["id"] == original["account"]["id"]
    assert accounts.get("/v1/wallet", headers=headers(original)).status_code == 401
    assert (
        accounts.get("/v1/wallet", headers=headers(replaced)).json()["available_minor"] == 1_000_000
    )
    assert (
        accounts.post("/v1/auth/unlock", headers=headers(replaced), json={"pin": PIN}).status_code
        == 200
    )
    recovery = verification(
        challenge(accounts, purpose="recover"),
        device_id=original["account"]["device_id"],
        recovery_code=original["recovery_code"],
    )
    assert (
        accounts.post("/v1/auth/verify-code", json=recovery).json()["error"]["code"]
        == "invalid_recovery"
    )
    recovery["recovery_code"] = replaced["recovery_code"]
    assert accounts.post("/v1/auth/verify-code", json=recovery).status_code == 200


def test_confirmation_is_bound_atomic_expiring_and_safe_to_replay(accounts, monkeypatch):
    account = register(accounts)
    key = str(uuid4())
    proof = confirmation(accounts, account, key)
    auth = {**headers(account), "Idempotency-Key": key, "X-Confirmation": proof}
    changed = accounts.post("/v1/batches", headers=auth, json={"recipients": recipients(60_000)})
    assert changed.json()["error"]["code"] == "confirmation_required"
    wrong_key = accounts.post(
        "/v1/batches",
        headers={**auth, "Idempotency-Key": str(uuid4())},
        json={"recipients": recipients()},
    )
    assert wrong_key.status_code == 403
    created = accounts.post("/v1/batches", headers=auth, json={"recipients": recipients()})
    assert created.status_code == 201
    replay = accounts.post(
        "/v1/batches",
        headers={**headers(account), "Idempotency-Key": key},
        json={"recipients": recipients()},
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == created.json()["id"]
    assert accounts.get("/v1/wallet", headers=headers(account)).json()["reserved_minor"] == 50_000
    expensive = recipients(1_000_000)
    expensive_key = str(uuid4())
    expensive_proof = confirmation(accounts, account, expensive_key, expensive)
    rejected = accounts.post(
        "/v1/batches",
        headers={
            **headers(account),
            "Idempotency-Key": expensive_key,
            "X-Confirmation": expensive_proof,
        },
        json={"recipients": expensive},
    )
    assert rejected.json()["error"]["code"] == "insufficient_funds"
    with accounts.app.state.auth_service.database.transaction() as connection:
        assert (
            connection.execute(
                "SELECT consumed FROM confirmations WHERE token_hash=?",
                (token_hash(expensive_proof),),
            ).fetchone()[0]
            == 0
        )
    import time

    future = int(time.time()) + 121
    monkeypatch.setattr("fundme.auth.time.time", lambda: future)
    expired = accounts.post(
        "/v1/batches",
        headers={
            **headers(account),
            "Idempotency-Key": expensive_key,
            "X-Confirmation": expensive_proof,
        },
        json={"recipients": expensive},
    )
    assert expired.json()["error"]["code"] == "confirmation_required"


def test_accounts_cannot_read_or_spend_another_wallet(accounts):
    first = register(accounts)
    key = str(uuid4())
    proof = confirmation(accounts, first, key)
    created = accounts.post(
        "/v1/batches",
        headers={**headers(first), "Idempotency-Key": key, "X-Confirmation": proof},
        json={"recipients": recipients()},
    ).json()
    second = register(accounts, "08032345678")
    assert accounts.get(f"/v1/batches/{created['id']}", headers=headers(second)).status_code == 404
    assert (
        accounts.get(
            f"/v1/batches/lookup?idempotency_key={key}", headers=headers(second)
        ).status_code
        == 404
    )
    assert (
        accounts.get(
            f"/v1/recharges/{created['items'][0]['id']}/receipt", headers=headers(second)
        ).status_code
        == 404
    )
    stolen = accounts.post(
        "/v1/batches",
        headers={**headers(second), "Idempotency-Key": key, "X-Confirmation": proof},
        json={"recipients": recipients()},
    )
    assert stolen.status_code == 403
    assert accounts.get("/v1/batches", headers=headers(second)).json() == []


def test_browser_cookie_origin_and_remember_choice(accounts):
    payload = verification(challenge(accounts), remember_device=False)
    assert (
        accounts.post(
            "/v1/auth/verify-code", headers={"Origin": "https://untrusted.example"}, json=payload
        ).status_code
        == 403
    )
    response = accounts.post("/v1/auth/verify-code", json=payload)
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert "Max-Age" not in cookie
    assert accounts.post("/v1/auth/unlock", json={"pin": PIN}).status_code == 403
    assert (
        accounts.post(
            "/v1/auth/unlock", headers={"Authorization": "Something invalid"}, json={"pin": PIN}
        ).status_code
        == 401
    )
    assert (
        accounts.post(
            "/v1/auth/unlock", headers={"Origin": "http://localhost:8081"}, json={"pin": PIN}
        ).status_code
        == 200
    )


def test_concurrent_verification_can_create_only_one_session(accounts):
    payload = verification(challenge(accounts), replace_device=False)
    service = accounts.app.state.auth_service

    def finish():
        try:
            return service.finish(**payload)
        except DomainError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: finish(), range(3)))
    assert sum(isinstance(result, dict) for result in results) == 1
    assert results.count("code_expired") == 2


def test_non_simulated_accounts_start_at_zero(tmp_path):
    app = create_app(
        Settings(environment="test", test_otp=OTP, database_path=tmp_path / "empty.sqlite3")
    )
    with TestClient(app) as client:
        result = register(client)
        wallet = client.get("/v1/wallet", headers=headers(result)).json()
        assert wallet["available_minor"] == 0 and wallet["is_demo"] is False
        assert (
            client.post(
                f"/v1/batches/{uuid4()}/simulate",
                headers=headers(result),
                json={"scenario": "successful"},
            ).status_code
            == 404
        )
