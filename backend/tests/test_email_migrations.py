import gzip
import hashlib
import json

import pytest
from financial_support import fund, recipient, register

from fundme.auth import AuthService
from fundme.database import SCHEMA_VERSION, Database
from fundme.domain import DomainError
from fundme.operations import TABLES, backup_database, logical_restore, verify_store
from fundme.service import WalletService


def legacy_store(db, settings):
    """Create the previous release's schema in a disposable test database only."""
    auth, user = register(db, settings)
    fund(db, settings, user.account_id)
    WalletService(db, airtime_provider="flutterwave", provider_mode="test").create_batch(
        user.account_id, "legacy_pending_batch_key", [recipient()]
    )
    challenge = auth.request_code(user.phone_number, "signin", "127.0.0.1")
    with db.transaction(write=True) as connection:
        connection.execute("DROP INDEX accounts_email_unique")
        connection.execute("DROP INDEX otp_challenges_email")
        connection.execute("ALTER TABLE accounts DROP COLUMN email")
        connection.execute("ALTER TABLE accounts DROP COLUMN email_verified_at")
        connection.execute("ALTER TABLE otp_challenges DROP COLUMN email")
        connection.execute(
            "DELETE FROM schema_migrations WHERE version=6"
            if db.is_postgres
            else "PRAGMA user_version=6"
        )
    return user, challenge


# Reproduce the older backup format so restore compatibility is tested with records from before
# email support.
def legacy_archive(db, path):
    digest, counts, lines = hashlib.sha256(), {}, []

    def emit(value):
        line = json.dumps(value, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        lines.append(line)
        digest.update(line)

    emit({"format": "fundme-logical-v1", "schema_version": 6})
    with db.transaction() as connection:
        for table in TABLES:
            counts[table] = 0
            for row in connection.execute(f"SELECT * FROM {table}"):
                emit({"table": table, "row": dict(row)})
                counts[table] += 1
    lines.append(json.dumps({"sha256": digest.hexdigest(), "counts": counts}).encode() + b"\n")
    path.write_bytes(gzip.compress(b"".join(lines)))


def test_email_migration_preserves_existing_wallets_sessions_and_phone_codes(
    production_database, provider_settings
):
    db = production_database
    user, challenge = legacy_store(db, provider_settings)
    with pytest.raises(RuntimeError, match="migrations"):
        db.check_schema()
    db.initialize()
    db.initialize()
    db.check_schema()
    assert verify_store(db)["financial_reconciliation"] == "ok"
    assert WalletService(db).wallet(user.account_id)["available_minor"] == 90_000
    with db.transaction() as connection:
        row = connection.execute("SELECT * FROM accounts").fetchone()
        assert row["email"] is None and row["email_verified_at"] is None
        assert connection.execute("SELECT COUNT(*) FROM ledger_entries").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM ledger_postings").fetchone()[0] == 2
    auth = AuthService(db, provider_settings)
    result = auth.finish(
        challenge_id=challenge["challenge_id"],
        code="246810",
        pin="583196",
        name="",
        device_id=user.device_id,
        device_name="Browser",
        replace_device=False,
    )
    assert result["account"]["id"] == user.account_id
    assert result["account"]["email"] is None


def test_previous_logical_backups_restore_with_unverified_email_and_original_checksum(
    production_database, provider_settings, tmp_path
):
    source = Database(tmp_path / "previous.sqlite3")
    source.initialize()
    user, _ = legacy_store(source, provider_settings)
    path = tmp_path / "previous.jsonl.gz"
    legacy_archive(source, path)
    before = path.read_bytes()
    target = production_database
    report = logical_restore(path, target)
    assert report["schema_version"] == SCHEMA_VERSION
    assert report["dispatch"] == "blocked_pending_restore_reconciliation"
    assert path.read_bytes() == before
    assert WalletService(target).wallet(user.account_id)["available_minor"] == 90_000
    with target.transaction() as connection:
        row = connection.execute("SELECT * FROM accounts").fetchone()
        assert row["email"] is None and row["email_verified_at"] is None
        assert all(row[0] is None for row in connection.execute("SELECT email FROM otp_challenges"))
    with pytest.raises(DomainError, match="paused"):
        WalletService(target).create_batch(user.account_id, "blocked_restored_batch", [recipient()])

    corrupted = tmp_path / "corrupted.jsonl.gz"
    content = gzip.decompress(before).replace(b'"name":"Ada"', b'"name":"Changed"', 1)
    assert content != gzip.decompress(before)
    corrupted.write_bytes(gzip.compress(content))
    empty = Database(tmp_path / "empty.sqlite3")
    empty.initialize()
    with pytest.raises(ValueError, match="checksum"):
        logical_restore(corrupted, empty)
    with empty.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM wallets").fetchone()[0] == 0


def test_previous_sqlite_backup_is_migrated_only_at_the_new_restore_destination(
    tmp_path, provider_settings
):
    source = Database(tmp_path / "retained.sqlite3")
    source.initialize()
    user, _ = legacy_store(source, provider_settings)
    before = source.path.read_bytes()
    destination = tmp_path / "restored.sqlite3"
    report = backup_database(source.path, destination, restore=True)
    assert source.path.read_bytes() == before
    with source.transaction() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 6
    assert report["schema_version"] == SCHEMA_VERSION
    assert report["dispatch"] == "blocked_pending_restore_reconciliation"
    restored = Database(destination)
    restored.check_schema()
    assert WalletService(restored).wallet(user.account_id)["available_minor"] == 90_000
    assert verify_store(restored)["financial_reconciliation"] == "ok"
