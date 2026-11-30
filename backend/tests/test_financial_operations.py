import gzip
import json
import sqlite3
from dataclasses import replace
from uuid import uuid4

import httpx
import psycopg
import pytest
from financial_support import fund, provider_for, recipient, register

from fundme.domain import DomainError
from fundme.funding import FundingService
from fundme.operations import logical_backup, logical_restore, verify_store
from fundme.push import PushService
from fundme.service import WalletService, timestamp
from fundme.timeline import timeline
from fundme.worker import Worker


# Resolve the first alert before delivering another event to check that two disputes stay
# distinct.
def test_another_dispute_on_the_same_wallet_reinstates_the_spending_hold(
    production_database, provider_settings
):
    db = production_database
    _, user = register(db, provider_settings)
    service, intent, _ = fund(db, provider_settings, user.account_id)
    worker = Worker(db, provider_settings, service.provider)
    for event_id in ("first-dispute", "second-dispute"):
        event = {"id": event_id, "event": "chargeback", "data": {"tx_ref": intent["reference"]}}
        service.ingest_webhook(
            json.dumps(event).encode(), {"verif-hash": provider_settings.flutterwave_webhook_secret}
        )
        with db.transaction() as connection:
            identity = connection.execute(
                "SELECT id FROM webhook_inbox WHERE event_key=?", (event_id,)
            ).fetchone()[0]
        for _ in range(2):
            worker.webhook({"aggregate_id": identity})
        with pytest.raises(DomainError, match="payment review"):
            worker.wallets.create_batch(user.account_id, "disputed-wallet-batch", [recipient()])
        with db.transaction(write=True) as connection:
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM reconciliation_alerts "
                    "WHERE kind='payment_dispute' AND aggregate_id=? AND resolved_at IS NULL",
                    (user.account_id,),
                ).fetchone()[0]
                == 1
            )
            connection.execute(
                "UPDATE reconciliation_alerts SET resolved_at=? WHERE resolved_at IS NULL",
                (timestamp(),),
            )


def test_portable_backup_restores_money_evidence_and_blocks_dispatch(
    production_database, provider_settings, tmp_path
):
    source = production_database
    _, user = register(source, provider_settings)
    fund(source, provider_settings, user.account_id)
    wallets = WalletService(source, airtime_provider="flutterwave", provider_mode="test")
    wallets.create_batch(user.account_id, "backup_pending_batch_12", [recipient()])
    path = tmp_path / "finance-backup.gz"
    logical_backup(source, path)
    from fundme.database import Database

    destination = Database(tmp_path / "restored.sqlite3")
    destination.initialize()
    report = logical_restore(path, destination)
    assert report["dispatch"] == "blocked_pending_restore_reconciliation"
    assert verify_store(destination)["financial_reconciliation"] == "ok"
    assert WalletService(destination).wallet(user.account_id)["available_minor"] == 90_000
    with destination.transaction() as connection:
        assert connection.execute("SELECT started_at FROM provider_dispatches").fetchone()[0]
    with pytest.raises(DomainError, match="paused"):
        WalletService(destination).create_batch(
            user.account_id, "no_restore_replay_123", [recipient()]
        )
    with pytest.raises(ValueError, match="empty"):
        logical_restore(path, destination)
    # Corruption rolls the whole destination back, including the imported accounts.
    content = gzip.decompress(path.read_bytes()).replace(
        b'"amount_minor":100000', b'"amount_minor":100001', 1
    )
    bad = tmp_path / "corrupted.gz"
    bad.write_bytes(gzip.compress(content))
    clean = Database(tmp_path / "rollback.sqlite3")
    clean.initialize()
    with pytest.raises(ValueError, match="checksum"):
        logical_restore(bad, clean)
    with clean.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0


def test_history_cursor_orders_deposits_and_recharges_without_gaps(
    production_database, provider_settings
):
    db = production_database
    _, user = register(db, provider_settings)
    _, first, _ = fund(db, provider_settings, user.account_id)
    wallets = WalletService(db, airtime_provider="flutterwave", provider_mode="test")
    batch, _ = wallets.create_batch(user.account_id, "timeline_batch_123456", [recipient()])
    _, last, _ = fund(db, provider_settings, user.account_id, key="timeline_deposit_1234")
    ids, cursor = [], None
    while True:
        page = timeline(
            wallets,
            user.account_id,
            kind="all",
            query="",
            status="all",
            network="all",
            limit=1,
            cursor=cursor,
        )
        ids.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert ids == [last["id"], batch["id"], first["id"]]
    only_deposits = timeline(
        wallets,
        user.account_id,
        kind="deposits",
        query="",
        status="successful",
        network="all",
        limit=20,
        cursor=None,
    )
    assert [item["kind"] for item in only_deposits["items"]] == ["deposit", "deposit"]
    network = timeline(
        wallets,
        user.account_id,
        kind="all",
        query="",
        status="pending",
        network="MTN",
        limit=20,
        cursor=None,
    )
    assert len(network["items"]) == 1 and network["items"][0]["id"] == batch["id"]


def test_notification_delivery_tracks_receipt_and_respects_revocation(
    production_database, provider_settings
):
    db, settings = production_database, replace(provider_settings, push_enabled=True)
    auth, user = register(db, settings)
    fund(db, settings, user.account_id)
    requests = []

    def transport(request):
        import json

        requests.append(json.loads(request.content))
        if request.url.path.endswith("getReceipts"):
            return httpx.Response(200, json={"data": {"ticket-1": {"status": "ok"}}})
        return httpx.Response(200, json={"data": {"status": "ok", "id": "ticket-1"}})

    push = PushService(db, settings, transport=httpx.MockTransport(transport))
    push.register(user, "ExponentPushToken[test_token_for_device_123]")
    wallets = WalletService(db)
    wallets.set_preferences(user.account_id, 95_000, True)
    wallets.create_batch(user.account_id, "notify_batch_key_1234", [recipient()])
    with db.transaction() as connection:
        job = dict(connection.execute("SELECT * FROM jobs WHERE kind='push'").fetchone())
    assert push.process(job) == 900
    assert "amount" not in str(requests[0]) and user.phone_number not in str(requests[0])
    assert push.process(job) is None
    with db.transaction() as connection:
        assert connection.execute("SELECT status FROM push_deliveries").fetchone()[0] == "delivered"
    auth.revoke(user, user.device_id, "583196")
    with db.transaction() as connection:
        assert connection.execute("SELECT revoked_at FROM push_tokens").fetchone()[0]


def test_checkout_uses_fixed_return_and_never_accepts_an_untrusted_link(provider_settings):
    captured = []

    def transport(request):
        import json

        captured.append(json.loads(request.content))
        return httpx.Response(
            200, json={"status": "success", "data": {"link": "https://attacker.example/pay"}}
        )

    from fundme.providers import EvidenceMismatch

    with pytest.raises(EvidenceMismatch):
        provider_for(provider_settings, transport).create_checkout(
            {"reference": "funding-ref", "amount_minor": 10_000, "email": "ada@example.com"},
            {"name": "Ada", "phone_number": "+2348031234567"},
        )
    assert captured[0]["redirect_url"] == "https://api.fundme.example/v1/payments/return"
    assert captured[0]["tx_ref"] == "funding-ref"


def test_sandbox_deposit_verification_must_not_credit_a_local_wallet(
    production_database, provider_settings
):
    db = production_database
    WalletService(db).create_demo_wallet("local")
    with pytest.raises(DomainError):
        FundingService(db, provider_for(provider_settings)).create(
            "local", "local_funding_key_123", 10_000, "ada@example.com"
        )


def test_database_rejects_sample_credit_into_provider_wallet(
    production_database, provider_settings
):
    db = production_database
    _, user = register(db, provider_settings)
    with pytest.raises((sqlite3.IntegrityError, psycopg.errors.RaiseException)):
        with db.transaction(write=True) as connection:
            connection.execute(
                "INSERT INTO ledger_entries (id, wallet_id, kind, amount_minor, reference, "
                "created_at) VALUES (?, ?, 'demo_credit', 100000, ?, ?)",
                (str(uuid4()), user.account_id, str(uuid4()), timestamp()),
            )
    assert WalletService(db).wallet(user.account_id)["balance_minor"] == 0
