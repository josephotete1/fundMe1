import os
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import httpx
import psycopg
import pytest
from psycopg import sql

from fundme.auth import AuthService
from fundme.config import Settings
from fundme.database import Database
from fundme.domain import Recipient
from fundme.funding import FundingService
from fundme.jobs import JobQueue
from fundme.providers import DepositProof, Flutterwave


# Run the same accounting scenarios on SQLite and on disposable PostgreSQL when configured.
@pytest.fixture(params=["sqlite", "postgres"])
def production_database(request, tmp_path):
    if request.param == "sqlite":
        db = Database(tmp_path / "finance.sqlite3")
        db.initialize()
        yield db
        return
    url = os.environ.get("FUNDME_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("FUNDME_TEST_POSTGRES_URL enables real PostgreSQL integration tests")
    name = "fundme_test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    parsed = urlsplit(url)
    db = Database(urlunsplit(parsed._replace(path="/" + name)))
    try:
        db.initialize()
        db.initialize()  # second process/startup must be harmless
        yield db
    finally:
        with psycopg.connect(url, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def provider_settings():
    return Settings(
        environment="test",
        test_otp="246810",
        payment_provider="flutterwave",
        airtime_provider="flutterwave",
        flutterwave_secret_key="FLWSECK_TEST-contract-fixture",
        flutterwave_webhook_secret="contract-webhook-secret-" * 2,
        public_api_url="https://api.fundme.example",
        payment_return_url="https://fundme.example",
        flutterwave_airtime_billers={"MTN": {"biller_code": "BIL099", "item_code": "AT099"}},
    )


def register(db, settings):
    auth = AuthService(db, settings)
    challenge = auth.request_code("08031234567", "register", "127.0.0.1")
    result = auth.finish(
        challenge_id=challenge["challenge_id"],
        code="246810",
        pin="583196",
        name="Ada",
        device_id="test_authorized_device",
        device_name="Pixel",
        replace_device=False,
    )
    return auth, auth.authenticate(result["token"])


# Intercept the provider's HTTP calls so each test can control the evidence returned to the
# worker.
def provider_for(settings, handler=None):
    def fail(_):
        raise AssertionError("Unexpected provider request")

    return Flutterwave(settings, transport=httpx.MockTransport(handler or fail))


def fund(db, settings, wallet_id, amount=100_000, key="deposit_key_123456"):
    JobQueue(db).heartbeat("financial")
    provider = provider_for(settings)
    service = FundingService(db, provider)
    intent, _ = service.create(wallet_id, key, amount, "ada@example.com")
    proof = DepositProof(
        "flutterwave",
        "test",
        str(int(uuid4().hex[:10], 16)),
        intent["reference"],
        amount,
        "NGN",
        "a" * 64,
    )
    service.credit(intent["id"], proof)
    return service, intent, proof


def recipient(amount=10_000):
    return Recipient("08031234567", "Ada", "MTN", amount)
