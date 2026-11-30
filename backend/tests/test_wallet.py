import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from simulator import simulate_batch

from fundme.database import Database
from fundme.domain import (
    DEMO_OPENING_BALANCE_MINOR,
    DEMO_WALLET_ID,
    DomainError,
    Network,
    Outcome,
    Recipient,
)
from fundme.service import WalletService


def recipient(amount=10_000, phone="08012345678", name="Ada"):
    return Recipient(phone, name, Network.MTN, amount)


def create(service, recipients=None, key=None):
    return service.create_batch(DEMO_WALLET_ID, key or str(uuid4()), recipients or [recipient()])[0]


# Feed a provider outcome into wallet accounting so tests can inspect the resulting debit or
# release.
def settle(service, item, outcome, event=None):
    return service.record_verified_outcome(
        DEMO_WALLET_ID,
        item["id"],
        provider="test-provider",
        event_id=event or str(uuid4()),
        outcome=outcome,
    )


def test_demo_credit_is_durable_and_only_granted_once(service):
    batch = create(service)
    settle(service, batch["items"][0], Outcome.SUCCESSFUL)
    restarted = WalletService(Database(service.database.path))
    restarted.database.initialize()
    restarted.create_demo_wallet(DEMO_WALLET_ID)
    assert restarted.wallet(DEMO_WALLET_ID)["balance_minor"] == 990_000
    assert restarted.batch(DEMO_WALLET_ID, batch["id"])["status"] == "successful"


def test_full_balance_can_be_reserved_and_next_batch_is_blocked(service):
    batch = create(service, [recipient(DEMO_OPENING_BALANCE_MINOR)])
    wallet = service.wallet(DEMO_WALLET_ID)
    assert wallet["available_minor"] == 0
    assert wallet["reserved_minor"] == DEMO_OPENING_BALANCE_MINOR
    assert batch["items"][0]["status"] == "pending"
    with pytest.raises(DomainError, match="entire batch"):
        create(service)


def test_unaffordable_batch_does_not_create_any_items_or_holds(service):
    with pytest.raises(DomainError) as error:
        create(service, [recipient(600_000), recipient(600_000, "09012345678", "Bola")])
    assert error.value.code == "insufficient_funds"
    assert error.value.details["shortfall_minor"] == 200_000
    with service.database.transaction() as connection:
        for table in ("batches", "recharges", "reservations", "provider_events"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_duplicate_and_concurrent_submissions_reserve_once(service):
    key, barrier = str(uuid4()), Barrier(8)

    def submit(_):
        barrier.wait()
        return service.create_batch(DEMO_WALLET_ID, key, [recipient()])

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(submit, range(8)))
    assert len({batch["id"] for batch, _ in results}) == 1
    assert sum(created for _, created in results) == 1
    assert service.wallet(DEMO_WALLET_ID)["reserved_minor"] == 10_000
    with pytest.raises(DomainError) as error:
        create(service, [recipient(20_000)], key)
    assert error.value.code == "idempotency_conflict"


def test_two_competing_batches_cannot_overspend(service):
    barrier = Barrier(2)

    def submit(_):
        barrier.wait()
        try:
            create(service, [recipient(600_000)])
            return "created"
        except DomainError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, range(2)))
    assert sorted(results) == ["created", "insufficient_funds"]
    assert service.wallet(DEMO_WALLET_ID)["available_minor"] == 400_000


def test_mixed_outcomes_preserve_pending_funds_and_release_only_failed_amounts(service):
    batch = create(
        service,
        [recipient(10_000), recipient(20_000, "09012345678"), recipient(30_000, "07012345678")],
    )
    result = simulate_batch(service, DEMO_WALLET_ID, batch["id"], "mixed")
    assert [item["status"] for item in result["items"]] == ["successful", "failed", "pending"]
    assert not result["is_final"]
    assert result["status"] == "processing"
    wallet = service.wallet(DEMO_WALLET_ID)
    assert (wallet["balance_minor"], wallet["reserved_minor"], wallet["available_minor"]) == (
        990_000,
        30_000,
        960_000,
    )
    result = simulate_batch(service, DEMO_WALLET_ID, batch["id"], "successful")
    assert result["is_final"] and result["status"] == "partial"
    assert service.wallet(DEMO_WALLET_ID)["reserved_minor"] == 0
    assert service.wallet(DEMO_WALLET_ID)["balance_minor"] == 960_000


@pytest.mark.parametrize("outcome", [Outcome.SUCCESSFUL, Outcome.FAILED])
def test_duplicate_events_and_repeated_final_outcomes_have_one_accounting_effect(service, outcome):
    item = create(service)["items"][0]
    settle(service, item, outcome, "event-one")
    settle(service, item, outcome, "event-one")
    settle(service, item, outcome, "event-two")
    settle(service, item, Outcome.PENDING, "late-pending-event")
    wallet = service.wallet(DEMO_WALLET_ID)
    assert wallet["reserved_minor"] == 0
    assert wallet["balance_minor"] == (990_000 if outcome == Outcome.SUCCESSFUL else 1_000_000)
    with service.database.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM provider_events").fetchone()[0] == 3


def test_conflicting_final_outcome_is_rejected_and_audited(service):
    item = create(service)["items"][0]
    settle(service, item, Outcome.SUCCESSFUL)
    for _ in range(2):
        with pytest.raises(DomainError) as error:
            settle(service, item, Outcome.FAILED, "contradictory-event")
        assert error.value.code == "conflicting_outcome"
    assert service.wallet(DEMO_WALLET_ID)["balance_minor"] == 990_000
    with service.database.transaction() as connection:
        assert (
            connection.execute(
                "SELECT disposition FROM provider_events WHERE event_id = 'contradictory-event'"
            ).fetchone()[0]
            == "rejected"
        )


def test_provider_event_identity_cannot_be_reused_for_another_item(service):
    batch = create(service, [recipient(), recipient(phone="09012345678")])
    settle(service, batch["items"][0], Outcome.SUCCESSFUL, "shared-event")
    with pytest.raises(DomainError) as error:
        settle(service, batch["items"][1], Outcome.SUCCESSFUL, "shared-event")
    assert error.value.code == "event_conflict"
    assert service.wallet(DEMO_WALLET_ID)["reserved_minor"] == 10_000


def test_reopening_and_pending_checks_do_not_resubmit_or_release(service):
    key = str(uuid4())
    original = create(service, key=key)
    restarted = WalletService(Database(service.database.path))
    recovered = restarted.find_batch_by_key(DEMO_WALLET_ID, key)
    assert recovered == original
    simulate_batch(restarted, DEMO_WALLET_ID, original["id"], "pending")
    assert len(restarted.batches(DEMO_WALLET_ID)) == 1
    assert restarted.wallet(DEMO_WALLET_ID)["reserved_minor"] == 10_000
    assert restarted.recent_numbers(DEMO_WALLET_ID) == []


def test_normalized_duplicate_numbers_rejected_but_later_batches_allowed(service):
    with pytest.raises(DomainError) as error:
        create(service, [recipient(), recipient(phone="+234 801 234 5678")])
    assert error.value.code == "duplicate_recipient"
    key = str(uuid4())
    first = create(service, key=key)
    replay = create(service, [recipient(phone="2348012345678")], key)
    assert first["id"] == replay["id"]
    assert create(service)["id"] != first["id"]


def test_recent_numbers_are_unique_and_only_last_four_successes_with_no_default_amount(service):
    for digit in range(6):
        item = create(service, [recipient(phone=f"0801234567{digit}")])["items"][0]
        settle(service, item, Outcome.SUCCESSFUL)
    repeated = create(service, [recipient(phone="08012345672", name="Updated name")])["items"][0]
    settle(service, repeated, Outcome.SUCCESSFUL)
    failed = create(service, [recipient(phone="08012345679")])["items"][0]
    settle(service, failed, Outcome.FAILED)
    recent = service.recent_numbers(DEMO_WALLET_ID)
    assert [row["phone_number"] for row in recent] == [
        "+2348012345672",
        "+2348012345675",
        "+2348012345674",
        "+2348012345673",
    ]
    assert recent[0]["name"] == "Updated name"
    assert all("amount_minor" not in row for row in recent)


def test_receipts_require_success_and_do_not_expose_wallet_credentials(service):
    item = create(service)["items"][0]
    with pytest.raises(DomainError) as error:
        service.receipt(DEMO_WALLET_ID, item["id"])
    assert error.value.code == "receipt_not_ready"
    settle(service, item, Outcome.SUCCESSFUL)
    receipt = service.receipt(DEMO_WALLET_ID, item["id"])
    assert receipt["reference"] == item["id"]
    assert receipt["amount_minor"] == 10_000
    assert receipt["status"] == "successful"
    assert not {"wallet_id", "token", "balance_minor", "idempotency_key"} & receipt.keys()


def test_batches_and_events_are_scoped_to_the_wallet(service):
    batch = create(service)
    service.create_demo_wallet("another-wallet")
    with pytest.raises(DomainError) as error:
        service.batch("another-wallet", batch["id"])
    assert error.value.status_code == 404
    assert service.batches("another-wallet") == []
    with pytest.raises(DomainError):
        service.record_verified_outcome(
            "another-wallet",
            batch["items"][0]["id"],
            provider="test",
            event_id="event",
            outcome=Outcome.SUCCESSFUL,
        )


def test_database_failure_rolls_back_all_reservations(service):
    with service.database.connection() as connection:
        connection.executescript("""
            CREATE TRIGGER reject_second BEFORE INSERT ON reservations
            WHEN (SELECT COUNT(*) FROM reservations) > 0 BEGIN
                SELECT RAISE(ABORT, 'injected failure');
            END;
        """)
    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        create(service, [recipient(), recipient(phone="09012345678")])
    assert service.batches(DEMO_WALLET_ID) == []
    assert service.wallet(DEMO_WALLET_ID)["reserved_minor"] == 0


def test_ledger_cannot_be_edited_or_deleted(service):
    with service.database.connection() as connection:
        for query in ("UPDATE ledger_entries SET amount_minor = 1", "DELETE FROM ledger_entries"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                connection.execute(query)


@pytest.mark.parametrize("amount", [True, 5_000.0, -100, 0, 4_999, 5_000_001])
def test_amounts_use_integer_minor_units_and_simulator_limits(service, amount):
    with pytest.raises(DomainError) as error:
        create(service, [recipient(amount)])
    assert error.value.code == "invalid_amount"
