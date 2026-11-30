"""Database outbox with expiring leases and fenced completion.

Jobs are created in the same transaction as the state they represent. A lost
worker lease permits another worker to resume; lease tokens prevent the old
worker from overwriting its successor's completion or retry state.
"""

import json
import time
from datetime import UTC, datetime
from uuid import uuid4

from fundme.database import Connection, Database


def now_text() -> str:
    return datetime.now(UTC).isoformat()


# A recent timestamp means the financial worker has checked in to pick up queued work.
def financial_worker_ready(connection: Connection) -> bool:
    row = connection.execute(
        "SELECT seen_at FROM worker_heartbeats WHERE name='financial'"
    ).fetchone()
    return row is not None and row["seen_at"] >= time.time() - 180


# Save the job with its business record. Its unique key prevents duplicate queue entries.
def enqueue(
    connection: Connection,
    kind: str,
    aggregate_id: str,
    dedupe_key: str,
    *,
    payload: dict | None = None,
    delay: int = 0,
) -> None:
    now = now_text()
    connection.execute(
        "INSERT INTO jobs (id, kind, aggregate_id, dedupe_key, payload, available_at, "
        "created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(dedupe_key) DO NOTHING",
        (
            str(uuid4()),
            kind,
            aggregate_id,
            dedupe_key,
            json.dumps(payload or {}),
            int(time.time()) + delay,
            now,
            now,
        ),
    )


def alert(
    connection: Connection,
    kind: str,
    aggregate_id: str,
    details: str,
    *,
    event_id: str | None = None,
) -> None:
    key = f"{kind}:{event_id or aggregate_id}"
    connection.execute(
        "INSERT INTO reconciliation_alerts (id, dedupe_key, kind, aggregate_id, details, "
        "created_at) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(dedupe_key) DO NOTHING",
        (str(uuid4()), key, kind, aggregate_id, details, now_text()),
    )


class JobQueue:
    def __init__(self, database: Database):
        self.database = database

    def claim(self, *, lease_seconds: int = 90) -> dict | None:
        """Give one worker temporary ownership. Another worker can resume the job after expiry."""
        now, token = int(time.time()), str(uuid4())
        with self.database.transaction(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM jobs WHERE (status='ready' AND available_at<=?) "
                "OR (status='running' AND lease_until<=?) ORDER BY available_at, id LIMIT 1",
                (now, now),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE jobs SET status='running', attempts=attempts+1, lease_token=?, "
                "lease_until=?, updated_at=? WHERE id=?",
                (token, now + lease_seconds, now_text(), row["id"]),
            )
            return {**dict(row), "lease_token": token, "attempts": row["attempts"] + 1}

    @staticmethod
    def owns(connection: Connection, job: dict) -> bool:
        return (
            connection.execute(
                (
                    "SELECT 1 FROM jobs WHERE id=? AND status='running' AND lease_token=? AND "
                    "lease_until>?"
                ),
                (job["id"], job["lease_token"], int(time.time())),
            ).fetchone()
            is not None
        )

    # Depending on the outcome, mark the job complete, delay its retry or flag it for review.
    def finish(
        self, job: dict, *, retry: int | None = None, error: str | None = None, review: bool = False
    ) -> bool:
        with self.database.transaction(write=True) as connection:
            if not self.owns(connection, job):
                return False
            connection.execute(
                "UPDATE jobs SET status=?, available_at=?, lease_until=NULL, lease_token=NULL, "
                "last_error=?, updated_at=? WHERE id=?",
                (
                    "review" if review else "ready" if retry is not None else "done",
                    int(time.time()) + (retry or 0),
                    error,
                    now_text(),
                    job["id"],
                ),
            )
            if review:
                alert(connection, "job_review", job["aggregate_id"], error or "Review required")
                if job["kind"] in {"funding_verify", "checkout"}:
                    connection.execute(
                        "UPDATE funding_intents SET status='review' "
                        "WHERE id=? AND status!='credited'",
                        (job["aggregate_id"],),
                    )
            return True

    def heartbeat(self, name: str) -> None:
        with self.database.transaction(write=True) as connection:
            connection.execute(
                "INSERT INTO worker_heartbeats VALUES (?, ?) ON CONFLICT(name) "
                "DO UPDATE SET seen_at=excluded.seen_at",
                (name, int(time.time())),
            )
