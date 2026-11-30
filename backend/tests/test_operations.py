import sqlite3
from uuid import uuid4

import pytest

from fundme.database import Database
from fundme.domain import DEMO_WALLET_ID, DomainError, Outcome, Recipient
from fundme.operations import backup_database, verify_database
from fundme.service import WalletService


# Back up a wallet while a purchase is outstanding to check that restoring also retains its
# reservation.
def test_backup_restores_a_pending_reservation_and_financial_audit(service, tmp_path):
    batch = service.create_batch(
        DEMO_WALLET_ID, str(uuid4()), [Recipient("08012345678", "Ada", "MTN", 50_000)]
    )[0]
    original = service.wallet(DEMO_WALLET_ID)
    backup = tmp_path / "backup.sqlite3"
    report = backup_database(service.database.path, backup)
    assert report["financial_reconciliation"] == "ok" and report["pending_recharges"] == 1
    assert backup.stat().st_mode & 0o777 == 0o600
    restored = tmp_path / "restored.sqlite3"
    report = backup_database(backup, restored, restore=True)
    assert report["dispatch"] == "blocked_pending_restore_reconciliation"
    database = Database(restored)
    database.initialize()
    wallet = WalletService(database)
    assert wallet.wallet(DEMO_WALLET_ID)["available_minor"] == original["available_minor"]
    with pytest.raises(DomainError, match="paused"):
        wallet.create_batch(
            DEMO_WALLET_ID, str(uuid4()), [Recipient("08012345678", "Ada", "MTN", 50_000)]
        )
    wallet.record_verified_outcome(
        DEMO_WALLET_ID,
        batch["items"][0]["id"],
        provider="test",
        event_id=str(uuid4()),
        outcome=Outcome.SUCCESSFUL,
    )
    assert verify_database(restored)["pending_recharges"] == 0
    assert wallet.wallet(DEMO_WALLET_ID)["balance_minor"] == 950_000


def test_backup_refuses_to_overwrite_or_create_a_missing_source(service, tmp_path):
    existing = tmp_path / "keep.txt"
    existing.write_text("keep")
    with pytest.raises(FileExistsError):
        backup_database(service.database.path, existing)
    assert existing.read_text() == "keep"
    missing = tmp_path / "missing.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        backup_database(missing, tmp_path / "new.sqlite3")
    assert not missing.exists()


def test_integrity_review_rejects_mismatched_batch_totals(service):
    batch = service.create_batch(
        DEMO_WALLET_ID, str(uuid4()), [Recipient("08012345678", "Ada", "MTN", 50_000)]
    )[0]
    with service.database.transaction(write=True) as connection:
        connection.execute("UPDATE batches SET total_minor=60000 WHERE id=?", (batch["id"],))
    with pytest.raises(ValueError, match="Financial reconciliation failed"):
        verify_database(service.database.path)
