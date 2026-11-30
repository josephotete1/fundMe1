from concurrent.futures import ThreadPoolExecutor
from itertools import count
from uuid import UUID, uuid4

from fundme.database import SCHEMA_VERSION, Database
from fundme.domain import DEMO_WALLET_ID, Outcome, Recipient


def purchase(service, amount=5000, name="Ada", phone="08012345678"):
    return service.create_batch(
        DEMO_WALLET_ID, str(uuid4()), [Recipient(phone, name, "MTN", amount)]
    )[0]


def finish(service, batch, outcome):
    return service.record_verified_outcome(
        DEMO_WALLET_ID,
        batch["items"][0]["id"],
        provider="test",
        event_id=str(uuid4()),
        outcome=outcome,
    )


# Insert purchases while paging to check that a saved cursor still gives stable older results.
def test_history_covers_every_page_without_duplicates_when_new_batches_arrive(service):
    originals = {purchase(service)["id"] for _ in range(63)}
    first = service.history(DEMO_WALLET_ID, limit=20)
    assert len(first["items"]) == 20
    new = purchase(service)
    seen = [item["id"] for item in first["items"]]
    cursor = first["next_cursor"]
    while cursor:
        page = service.history(DEMO_WALLET_ID, limit=20, cursor=cursor)
        seen.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]
    assert len(seen) == 63 and set(seen) == originals
    assert new["id"] not in seen


def test_history_filters_match_one_recipient_and_literal_search(service, monkeypatch):
    identifiers = count(1)
    # A short name can occur inside a random reference; that must not match every recipient.
    monkeypatch.setattr(
        "fundme.service.uuid4", lambda: UUID(f"ada00000-0000-4000-8000-{next(identifiers):012d}")
    )
    batch = service.create_batch(
        DEMO_WALLET_ID,
        str(uuid4()),
        [
            Recipient("08012345678", "Ada", "MTN", 5000),
            Recipient("08022345678", "Emeka", "AIRTEL", 10000),
        ],
    )[0]
    finish(service, batch, Outcome.SUCCESSFUL)
    assert len(service.history(DEMO_WALLET_ID, query="ada 50", status="successful")["items"]) == 1
    assert service.history(DEMO_WALLET_ID, query="ada", status="pending")["items"] == []
    assert len(service.history(DEMO_WALLET_ID, query=batch["id"], status="pending")["items"]) == 1
    assert len(service.history(DEMO_WALLET_ID, query="08022345678", network="AIRTEL")["items"]) == 1
    assert service.history(DEMO_WALLET_ID, query="%")["items"] == []


def test_low_balance_notifies_only_on_a_crossing_and_rearms_after_recovery(service):
    service.set_preferences(DEMO_WALLET_ID, 950_000, True)
    first = purchase(service, 60_000)
    assert (
        len(
            [
                item
                for item in service.notifications(DEMO_WALLET_ID)["items"]
                if item["kind"] == "low_balance"
            ]
        )
        == 1
    )
    second = purchase(service, 10_000)
    assert (
        len(
            [
                item
                for item in service.notifications(DEMO_WALLET_ID)["items"]
                if item["kind"] == "low_balance"
            ]
        )
        == 1
    )
    finish(service, first, Outcome.FAILED)
    purchase(service, 50_000)
    alerts = [
        item
        for item in service.notifications(DEMO_WALLET_ID)["items"]
        if item["kind"] == "low_balance"
    ]
    assert len(alerts) == 2
    finish(service, second, Outcome.SUCCESSFUL)
    assert (
        len(
            [
                item
                for item in service.notifications(DEMO_WALLET_ID)["items"]
                if item["kind"] == "low_balance"
            ]
        )
        == 2
    )


def test_final_batch_notification_waits_for_every_recipient_and_deduplicates(service):
    batch = service.create_batch(
        DEMO_WALLET_ID,
        str(uuid4()),
        [
            Recipient("08012345678", "Ada", "MTN", 5000),
            Recipient("08022345678", "Emeka", "AIRTEL", 10000),
        ],
    )[0]
    finish(service, batch, Outcome.SUCCESSFUL)
    assert service.notifications(DEMO_WALLET_ID)["items"] == []
    for _ in range(2):
        service.record_verified_outcome(
            DEMO_WALLET_ID,
            batch["items"][1]["id"],
            provider="test",
            event_id=str(uuid4()),
            outcome=Outcome.FAILED,
        )
    messages = service.notifications(DEMO_WALLET_ID)["items"]
    assert len(messages) == 1
    assert messages[0]["successful_count"] == 1 and messages[0]["failed_count"] == 1
    assert all(
        field not in messages[0] for field in ("phone_number", "balance", "amount_minor", "name")
    )
    service.read_notifications(DEMO_WALLET_ID)
    assert service.notifications(DEMO_WALLET_ID)["items"][0]["read_at"] is not None


def test_preferences_do_not_create_an_alert_for_an_already_low_wallet(service):
    purchase(service, 100_000)
    service.set_preferences(DEMO_WALLET_ID, 950_000, True)
    purchase(service, 10_000)
    assert service.notifications(DEMO_WALLET_ID)["items"] == []
    service.set_preferences(DEMO_WALLET_ID, 1_000_000, False)
    finish(service, purchase(service), Outcome.SUCCESSFUL)
    assert service.notifications(DEMO_WALLET_ID)["items"] == []


def test_concurrent_startups_apply_schema_once(tmp_path):
    path = tmp_path / "concurrent.sqlite3"
    # Establish WAL once; subsequent processes race only the transactional migration.
    with Database(path).connection() as connection:
        connection.execute("PRAGMA journal_mode = WAL")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: Database(path).initialize(), range(4)))
    with Database(path).connection() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
