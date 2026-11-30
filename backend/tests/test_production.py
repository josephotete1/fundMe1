import base64
import hashlib
import hmac
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from financial_support import fund, provider_for, recipient, register

from fundme.biometrics import BiometricService
from fundme.config import Settings
from fundme.domain import DomainError
from fundme.funding import FundingService
from fundme.jobs import JobQueue
from fundme.providers import EvidenceMismatch
from fundme.service import WalletService
from fundme.worker import Worker


# Verify that repeating a successful payment proof still produces one credit with balanced
# postings.
def test_deposit_replay_and_double_entry(production_database, provider_settings):
    db, settings = production_database, provider_settings
    _, user = register(db, settings)
    service, intent, proof = fund(db, settings, user.account_id)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert (
            list(pool.map(lambda _: service.credit(intent["id"], proof), range(4))) == [False] * 4
        )
    assert WalletService(db).wallet(user.account_id)["balance_minor"] == 100_000
    with db.transaction() as connection:
        assert (
            connection.execute("SELECT SUM(amount_minor) FROM ledger_postings").fetchone()[0] == 0
        )
        assert connection.execute("SELECT COUNT(*) FROM verified_deposits").fetchone()[0] == 1
    with (
        db.transaction(write=True) as connection,
        pytest.raises((sqlite3.IntegrityError, psycopg.errors.RaiseException)),
    ):
        connection.execute("UPDATE ledger_entries SET amount_minor=1")


def test_parallel_spending_never_overdraws_and_creates_outbox_atomically(
    production_database, provider_settings
):
    db, settings = production_database, provider_settings
    _, user = register(db, settings)
    fund(db, settings, user.account_id, 15_000)
    wallets = WalletService(db, airtime_provider="flutterwave", provider_mode="test")

    def spend(index):
        try:
            return wallets.create_batch(
                user.account_id, f"parallel_spend_{index:04d}", [recipient()]
            )[0]
        except DomainError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(spend, range(4)))
    assert sum(isinstance(r, dict) for r in results) == 1
    assert results.count("insufficient_funds") == 3
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM provider_dispatches").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM jobs WHERE kind='airtime'").fetchone()[0] == 1
        )
    assert wallets.wallet(user.account_id)["available_minor"] == 5_000


def test_lost_airtime_response_reconciles_without_resending(production_database, provider_settings):
    db, settings = production_database, provider_settings
    _, user = register(db, settings)
    fund(db, settings, user.account_id)
    wallets = WalletService(db, airtime_provider="flutterwave", provider_mode="test")
    batch, _ = wallets.create_batch(user.account_id, "lost_response_batch_key", [recipient()])
    with db.transaction(write=True) as connection:
        connection.execute("UPDATE jobs SET status='done' WHERE kind!='airtime'")
        reference = connection.execute("SELECT reference FROM provider_dispatches").fetchone()[0]
    sends = []

    def handler(request):
        if request.method == "POST":
            sends.append(json.loads(request.content))
            raise httpx.ReadTimeout("lost", request=request)
        if request.url.path.endswith("/history"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": [{"customer_reference": reference, "tx_ref": "CF_PROVIDER_REF"}]
                    if request.url.params["status"] == "Successful"
                    else [],
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "status": "successful",
                    "customer_reference": reference,
                    "tx_ref": "CF_PROVIDER_REF",
                    "customer_id": "08031234567",
                    "amount": "100.0000",
                    "currency": "NGN",
                    "country": "NG",
                    "product": "AIRTIME",
                },
            },
        )

    worker = Worker(db, settings, provider_for(settings, handler))
    assert worker.run_once()
    assert wallets.batch(user.account_id, batch["id"])["status"] == "pending"
    with db.transaction(write=True) as connection:
        connection.execute("UPDATE jobs SET available_at=0 WHERE kind='airtime'")
    # The network was withdrawn after dispatch. Its reference must still settle.
    remaining = replace(
        settings, flutterwave_airtime_billers={"GLO": {"biller_code": "G", "item_code": "A"}}
    )
    restarted = Worker(db, remaining, provider_for(remaining, handler))
    assert restarted.run_once()
    assert len(sends) == 1
    assert sends[0]["amount"] == 100 and isinstance(sends[0]["amount"], (int, float))
    assert wallets.batch(user.account_id, batch["id"])["status"] == "successful"
    assert wallets.wallet(user.account_id)["balance_minor"] == 90_000


def test_expired_worker_cannot_complete_successor_job(production_database, provider_settings):
    db = production_database
    _, user = register(db, provider_settings)
    service = FundingService(db, provider_for(provider_settings))
    JobQueue(db).heartbeat("financial")
    intent, _ = service.create(
        user.account_id, "lease_recovery_key_1234", 20_000, "ada@example.com"
    )
    queue = JobQueue(db)
    first = queue.claim()
    with db.transaction(write=True) as connection:
        connection.execute("UPDATE jobs SET lease_until=0 WHERE id=?", (first["id"],))
    second = queue.claim()
    assert first["id"] == second["id"]
    assert queue.finish(first, review=True) is False
    assert service.get(user.account_id, intent["id"])["status"] == "created"
    assert queue.finish(second, review=True) is True
    assert service.get(user.account_id, intent["id"])["status"] == "review"


def test_webhook_ack_is_durable_and_does_not_credit(production_database, provider_settings):
    db, settings = (
        production_database,
        replace(provider_settings, flutterwave_webhook_mode="hmac_sha256"),
    )
    _, user = register(db, settings)
    service = FundingService(db, provider_for(settings))
    JobQueue(db).heartbeat("financial")
    intent, _ = service.create(user.account_id, "webhook_intent_key_123", 20_000, "ada@example.com")
    raw = json.dumps(
        {
            "id": "event-1",
            "event": "charge.completed",
            "data": {
                "id": 1234,
                "tx_ref": intent["reference"],
                "status": "successful",
                "card": {"number": "not-persisted"},
            },
        }
    ).encode()
    signature = base64.b64encode(
        hmac.new(settings.flutterwave_webhook_secret.encode(), raw, hashlib.sha256).digest()
    ).decode()
    service.ingest_webhook(raw, {"flutterwave-signature": signature})
    service.ingest_webhook(raw, {"flutterwave-signature": signature})
    with pytest.raises(DomainError):
        service.ingest_webhook(raw + b" ", {"flutterwave-signature": signature})
    with pytest.raises(DomainError):
        service.ingest_webhook(raw, {"verif-hash": settings.flutterwave_webhook_secret})
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM webhook_inbox").fetchone()[0] == 1
        assert "card" not in connection.execute("SELECT payload FROM webhook_inbox").fetchone()[0]
        assert (
            connection.execute("SELECT COUNT(*) FROM jobs WHERE kind='webhook'").fetchone()[0] == 1
        )
    assert WalletService(db).wallet(user.account_id)["balance_minor"] == 0


def test_local_and_provider_test_funds_cannot_reach_live_dispatch(
    production_database, provider_settings
):
    db, settings = production_database, provider_settings
    _, user = register(db, settings)
    fund(db, settings, user.account_id)
    wallets = WalletService(db, airtime_provider="flutterwave", provider_mode="live")
    with pytest.raises(DomainError, match="configured provider"):
        wallets.create_batch(user.account_id, "prevent_live_spend_key", [recipient()])
    wallets.create_demo_wallet("local")
    wallets.create_batch("local", "local_simulator_key_12", [recipient()])
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM provider_dispatches").fetchone()[0] == 0


def test_biometric_confirmation_is_bound_and_cannot_replay(production_database, provider_settings):
    db = production_database
    auth, user = register(db, provider_settings)
    service = BiometricService(auth)
    private = ec.generate_private_key(ec.SECP256R1())
    public = base64.b64encode(
        private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    ).decode()
    service.enroll(user, "583196", public)
    challenge = service.challenge(user, "biometric_batch_key_12", [recipient()])
    signature = base64.b64encode(
        private.sign(challenge["payload"].encode(), ec.ECDSA(hashes.SHA256()))
    ).decode()
    with pytest.raises(DomainError):
        service.confirm(
            user, challenge["challenge_id"], signature, "different_batch_key_12", [recipient()]
        )
    result = service.confirm(
        user, challenge["challenge_id"], signature, "biometric_batch_key_12", [recipient()]
    )
    assert len(result["confirmation_token"]) >= 32
    with pytest.raises(DomainError):
        service.confirm(
            user, challenge["challenge_id"], signature, "biometric_batch_key_12", [recipient()]
        )
    expired = service.challenge(user, "biometric_batch_key_12", [recipient()])
    with db.transaction(write=True) as connection:
        connection.execute(
            "UPDATE biometric_challenges SET expires_at=0 WHERE id=?",
            (expired["challenge_id"],),
        )
    with pytest.raises(DomainError):
        service.confirm(
            user, expired["challenge_id"], signature, "biometric_batch_key_12", [recipient()]
        )
    invalid = service.challenge(user, "biometric_batch_key_12", [recipient()])
    with pytest.raises(DomainError, match="Device confirmation failed"):
        service.confirm(
            user, invalid["challenge_id"], signature, "biometric_batch_key_12", [recipient()]
        )
    corrected = base64.b64encode(
        private.sign(invalid["payload"].encode(), ec.ECDSA(hashes.SHA256()))
    ).decode()
    with pytest.raises(DomainError):
        service.confirm(
            user, invalid["challenge_id"], corrected, "biometric_batch_key_12", [recipient()]
        )
    outstanding = service.challenge(user, "biometric_batch_key_12", [recipient()])
    service.revoke(user, "583196")
    with pytest.raises(DomainError):
        service.confirm(
            user, outstanding["challenge_id"], signature, "biometric_batch_key_12", [recipient()]
        )
    with pytest.raises(DomainError):
        service.challenge(user, "biometric_batch_key_12", [recipient()])


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": 201},
        {"currency": "USD"},
        {"tx_ref": "another_reference"},
        {"account_id": "other"},
    ],
)
def test_provider_verification_rejects_mismatched_evidence(provider_settings, changes):
    data = {
        "id": 123,
        "tx_ref": "expected_reference",
        "amount": 200,
        "currency": "NGN",
        "status": "successful",
        "account_id": "merchant",
    }
    data.update(changes)
    provider = provider_for(
        replace(provider_settings, flutterwave_account_id="merchant"),
        lambda _: httpx.Response(200, json={"status": "success", "data": data}),
    )
    with pytest.raises(EvidenceMismatch):
        provider.verify_deposit(
            {"reference": "expected_reference", "currency": "NGN", "amount_minor": 20_000}, "123"
        )


def test_production_configuration_fails_closed():
    with pytest.raises(ValueError):
        Settings(environment="production")
    with pytest.raises(ValueError):
        Settings(
            environment="production",
            provider_mode="live",
            database_url="postgresql://user:password@remote/db",
        )


@pytest.mark.parametrize("environment", ["development", "test"])
def test_live_keys_cannot_enable_provider_processing_without_production_safeguards(
    provider_settings, environment
):
    with pytest.raises(ValueError, match="production safeguards"):
        replace(
            provider_settings,
            environment=environment,
            test_otp="",
            provider_mode="live",
            flutterwave_secret_key="FLWSECK-live-contract-fixture",
        )
