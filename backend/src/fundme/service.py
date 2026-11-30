import hashlib
import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from uuid import uuid4

from fundme.database import Connection, Database
from fundme.domain import (
    DEMO_MAX_RECIPIENTS,
    DEMO_OPENING_BALANCE_MINOR,
    DomainError,
    Outcome,
    Recipient,
)
from fundme.jobs import enqueue


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


class WalletService:
    def __init__(
        self, database: Database, *, airtime_provider: str = "", provider_mode: str = "test"
    ) -> None:
        self.database = database
        self.airtime_provider = airtime_provider
        self.provider_mode = provider_mode

    def create_wallet(self, wallet_id: str) -> None:
        with self.database.transaction(write=True) as connection:
            self.initialize_wallet(connection, wallet_id)

    def create_demo_wallet(self, wallet_id: str) -> None:
        """Grant sample funds once. This is not a deposit or payment verification API."""
        with self.database.transaction(write=True) as connection:
            self.initialize_wallet(connection, wallet_id, test_funds=True)

    @staticmethod
    def initialize_wallet(
        connection: Connection,
        wallet_id: str,
        *,
        test_funds: bool = False,
        provider_mode: str = "live",
    ) -> None:
        """Create the wallet within the caller's transaction, including registration."""
        now = timestamp()
        existing = connection.execute(
            "SELECT is_test FROM wallets WHERE id=?", (wallet_id,)
        ).fetchone()
        if existing and test_funds and not existing[0]:
            raise DomainError(
                "wallet_mode_mismatch", "Test credits cannot be added to this wallet.", 409
            )
        connection.execute(
            "INSERT INTO wallets (id, currency, created_at, is_test, provider_mode) "
            "VALUES (?, 'NGN', ?, ?, ?) ON CONFLICT(id) DO NOTHING",
            (
                wallet_id,
                now,
                int(test_funds or provider_mode == "test"),
                "local" if test_funds else provider_mode,
            ),
        )
        if test_funds:
            connection.execute(
                """INSERT INTO ledger_entries
                   (id, wallet_id, kind, amount_minor, reference, created_at)
                   VALUES (?, ?, 'demo_credit', ?, ?, ?) ON CONFLICT(reference) DO NOTHING""",
                (str(uuid4()), wallet_id, DEMO_OPENING_BALANCE_MINOR, f"demo:{wallet_id}", now),
            )
        WalletService._ensure_preferences(connection, wallet_id)

    @staticmethod
    def _ensure_preferences(connection: Connection, wallet_id: str) -> None:
        connection.execute(
            "INSERT INTO wallet_preferences (wallet_id, updated_at) VALUES (?, ?) "
            "ON CONFLICT(wallet_id) DO NOTHING",
            (wallet_id, timestamp()),
        )

    # Sum ledger entries, then subtract active reservations to find the amount available for
    # spending.
    @staticmethod
    def _wallet(connection: Connection, wallet_id: str) -> dict:
        row = connection.execute(
            """SELECT id, currency, is_test, provider_mode,
                COALESCE((SELECT SUM(amount_minor) FROM ledger_entries
                    WHERE wallet_id = wallets.id), 0) AS balance_minor,
                COALESCE((SELECT SUM(amount_minor) FROM reservations
                    WHERE wallet_id = wallets.id AND status = 'active'), 0) AS reserved_minor
               FROM wallets WHERE id = ?""",
            (wallet_id,),
        ).fetchone()
        if row is None:
            raise DomainError("wallet_not_found", "Wallet not found.", 404)
        data = dict(row)
        is_test = bool(data.pop("is_test"))
        # PostgreSQL SUM(bigint) returns Decimal. The public money contract is
        # integer kobo on both stores, including empty wallets and active holds.
        data["balance_minor"] = int(data["balance_minor"])
        data["reserved_minor"] = int(data["reserved_minor"])
        return {
            **data,
            "available_minor": data["balance_minor"] - data["reserved_minor"],
            "as_of": timestamp(),
            "is_demo": is_test,
        }

    def wallet(self, wallet_id: str) -> dict:
        with self.database.transaction() as connection:
            return self._wallet(connection, wallet_id)

    # Validate recipients, recognize retries and check funds before reserving the requested
    # batch total.
    def create_batch(
        self,
        wallet_id: str,
        idempotency_key: str,
        recipients: Sequence[Recipient],
        authorize: Callable[[Connection], None] | None = None,
    ) -> tuple[dict, bool]:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{16,128}", idempotency_key):
            raise DomainError("invalid_idempotency_key", "Supply a stable 16–128 character key.")
        if not 1 <= len(recipients) <= DEMO_MAX_RECIPIENTS:
            raise DomainError("invalid_batch_size", "A batch needs 1 to 50 recipients.")
        normalized = [recipient.normalized() for recipient in recipients]
        if len({recipient.phone_number for recipient in normalized}) != len(normalized):
            raise DomainError("duplicate_recipient", "A number can only appear once in a batch.")
        payload = [
            {
                "phone_number": recipient.phone_number,
                "name": recipient.name,
                "network": recipient.network,
                "amount_minor": recipient.amount_minor,
            }
            for recipient in normalized
        ]
        fingerprint = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        total = sum(recipient.amount_minor for recipient in normalized)
        with self.database.transaction(write=True) as connection:
            previous = connection.execute(
                "SELECT id, request_hash FROM batches WHERE wallet_id = ? AND idempotency_key = ?",
                (wallet_id, idempotency_key),
            ).fetchone()
            if previous:
                if previous["request_hash"] != fingerprint:
                    raise DomainError(
                        "idempotency_conflict",
                        "This request key belongs to a different batch.",
                        409,
                    )
                return self._batch(connection, wallet_id, previous["id"]), False
            if authorize:
                authorize(connection)
            if connection.execute(
                "SELECT 1 FROM operational_flags WHERE name='restore_review' AND value='required'"
            ).fetchone():
                raise DomainError(
                    "restore_review_required",
                    "Purchases are paused while restored payments are checked.",
                    503,
                )
            wallet = self._wallet(connection, wallet_id)
            if connection.execute(
                (
                    "SELECT 1 FROM reconciliation_alerts WHERE kind='payment_dispute' AND "
                    "aggregate_id=? AND resolved_at IS NULL"
                ),
                (wallet_id,),
            ).fetchone():
                raise DomainError(
                    "wallet_under_review",
                    "Your wallet needs a payment review before another recharge.",
                    409,
                )
            if total > wallet["available_minor"]:
                raise DomainError(
                    "insufficient_funds",
                    "The entire batch needs to fit within your available balance.",
                    409,
                    {
                        "total_minor": total,
                        "available_minor": wallet["available_minor"],
                        "shortfall_minor": total - wallet["available_minor"],
                    },
                )
            batch_id, now = str(uuid4()), timestamp()
            connection.execute(
                "INSERT INTO batches VALUES (?, ?, ?, ?, ?, ?)",
                (batch_id, wallet_id, idempotency_key, fingerprint, total, now),
            )
            for position, recipient in enumerate(normalized):
                recharge_id = str(uuid4())
                connection.execute(
                    """INSERT INTO recharges
                       (id, batch_id, position, phone_number, name, network, amount_minor,
                        status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
                    (
                        recharge_id,
                        batch_id,
                        position,
                        recipient.phone_number,
                        recipient.name,
                        recipient.network,
                        recipient.amount_minor,
                        now,
                    ),
                )
                connection.execute(
                    """INSERT INTO reservations
                       (recharge_id, wallet_id, amount_minor, status, created_at)
                       VALUES (?, ?, ?, 'active', ?)""",
                    (recharge_id, wallet_id, recipient.amount_minor, now),
                )
                if self.airtime_provider and wallet["provider_mode"] != "local":
                    if wallet["provider_mode"] != self.provider_mode:
                        raise DomainError(
                            "wallet_mode_mismatch",
                            "This wallet cannot use the configured provider.",
                            409,
                        )
                    connection.execute(
                        (
                            "INSERT INTO provider_dispatches (recharge_id, provider, reference)"
                            " VALUES (?, ?, ?)"
                        ),
                        (
                            recharge_id,
                            self.airtime_provider,
                            f"fm_air_{recharge_id.replace('-', '')}",
                        ),
                    )
                    enqueue(connection, "airtime", recharge_id, f"airtime:{recharge_id}")
            self._low_balance(connection, wallet_id, wallet["available_minor"] - total)
            return self._batch(connection, wallet_id, batch_id), True

    # Derive the combined batch result from its individual recipient outcomes.
    @staticmethod
    def _batch(connection: Connection, wallet_id: str, batch_id: str) -> dict:
        batch = connection.execute(
            "SELECT b.id, b.total_minor, b.created_at, w.is_test FROM batches b "
            "JOIN wallets w ON w.id=b.wallet_id WHERE b.id = ? AND b.wallet_id = ?",
            (batch_id, wallet_id),
        ).fetchone()
        if batch is None:
            raise DomainError("batch_not_found", "Batch not found.", 404)
        items = [
            dict(row)
            for row in connection.execute(
                """SELECT id, phone_number, name, network, amount_minor, status, created_at,
                      completed_at FROM recharges WHERE batch_id = ? ORDER BY position""",
                (batch_id,),
            )
        ]
        states = {item["status"] for item in items}
        final = "pending" not in states
        if states == {"pending"}:
            status = "pending"
        elif not final:
            status = "processing"
        elif len(states) == 1:
            status = next(iter(states))
        else:
            status = "partial"
        data = dict(batch)
        is_test = bool(data.pop("is_test"))
        return {
            **data,
            "currency": "NGN",
            "status": status,
            "is_final": final,
            "is_demo": is_test,
            "items": items,
            "successful_minor": sum(
                i["amount_minor"] for i in items if i["status"] == "successful"
            ),
            "failed_minor": sum(i["amount_minor"] for i in items if i["status"] == "failed"),
            "pending_minor": sum(i["amount_minor"] for i in items if i["status"] == "pending"),
        }

    def batch(self, wallet_id: str, batch_id: str) -> dict:
        with self.database.transaction() as connection:
            return self._batch(connection, wallet_id, batch_id)

    def batches(self, wallet_id: str, limit: int = 50) -> list[dict]:
        with self.database.transaction() as connection:
            ids = connection.execute(
                "SELECT id FROM batches WHERE wallet_id = ? ORDER BY created_at DESC, id LIMIT ?",
                (wallet_id, limit),
            ).fetchall()
            return [self._batch(connection, wallet_id, row["id"]) for row in ids]

    def find_batch_by_key(self, wallet_id: str, key: str) -> dict:
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT id FROM batches WHERE wallet_id = ? AND idempotency_key = ?",
                (wallet_id, key),
            ).fetchone()
            if row is None:
                raise DomainError("batch_not_found", "Batch not found.", 404)
            return self._batch(connection, wallet_id, row["id"])

    def record_verified_outcome(
        self, wallet_id: str, recharge_id: str, *, provider: str, event_id: str, outcome: Outcome
    ) -> dict:
        """Internal trust boundary. Call only after verification by a provider adapter.

        The worker calls this only after re-querying the provider. The explicitly
        enabled simulator can only resolve local test-wallet recharges.
        """
        outcome = Outcome(outcome)
        conflict = DomainError(
            "conflicting_outcome",
            "A confirmed outcome cannot be replaced. Reconciliation is needed.",
            409,
        )
        rejected = False
        with self.database.transaction(write=True) as connection:
            item = connection.execute(
                """SELECT r.* FROM recharges r JOIN batches b ON b.id = r.batch_id
                   WHERE r.id = ? AND b.wallet_id = ?""",
                (recharge_id, wallet_id),
            ).fetchone()
            if item is None:
                raise DomainError("recharge_not_found", "Recharge not found.", 404)
            previous = connection.execute(
                "SELECT * FROM provider_events WHERE provider = ? AND event_id = ?",
                (provider, event_id),
            ).fetchone()
            if previous:
                if previous["recharge_id"] != recharge_id or previous["outcome"] != outcome:
                    raise DomainError("event_conflict", "Provider event ID was reused.", 409)
                if previous["disposition"] == "rejected":
                    raise conflict
                return self._batch(connection, wallet_id, item["batch_id"])
            now, before = timestamp(), item["status"]
            after, disposition = before, "ignored"
            if before != "pending" and outcome not in {Outcome.PENDING, before}:
                rejected, disposition = True, "rejected"
            elif before == "pending" and outcome != Outcome.PENDING:
                after, disposition = outcome, "applied"
                if outcome == Outcome.SUCCESSFUL:
                    connection.execute(
                        """INSERT INTO ledger_entries VALUES (?, ?, 'airtime_debit', ?, ?, ?)""",
                        (
                            str(uuid4()),
                            wallet_id,
                            -item["amount_minor"],
                            f"recharge:{recharge_id}",
                            now,
                        ),
                    )
                # Success captures the reserved amount. A failed delivery makes it available for
                # another purchase.
                reservation_status = "captured" if outcome == Outcome.SUCCESSFUL else "released"
                connection.execute(
                    "UPDATE reservations SET status = ?, resolved_at = ? WHERE recharge_id = ?",
                    (reservation_status, now, recharge_id),
                )
                connection.execute(
                    "UPDATE recharges SET status = ?, completed_at = ? WHERE id = ?",
                    (outcome, now, recharge_id),
                )
            connection.execute(
                "INSERT INTO provider_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (provider, event_id, recharge_id, outcome, disposition, before, after, now),
            )
            result = self._batch(connection, wallet_id, item["batch_id"])
            if result["is_final"] and not rejected:
                preferences = connection.execute(
                    "SELECT notifications_enabled FROM wallet_preferences WHERE wallet_id=?",
                    (wallet_id,),
                ).fetchone()
                if preferences and preferences[0]:
                    notification_id = str(uuid4())
                    connection.execute(
                        """INSERT INTO notifications
                        (id, wallet_id, kind, batch_id, successful_count, failed_count,
                         created_at, dedupe_key) VALUES (?, ?, 'batch_final', ?, ?, ?, ?, ?)
                        ON CONFLICT(wallet_id, dedupe_key) DO NOTHING""",
                        (
                            notification_id,
                            wallet_id,
                            result["id"],
                            sum(i["status"] == "successful" for i in result["items"]),
                            sum(i["status"] == "failed" for i in result["items"]),
                            now,
                            f"batch:{result['id']}:final",
                        ),
                    )
                    existing_notification = connection.execute(
                        "SELECT id FROM notifications WHERE wallet_id=? AND dedupe_key=?",
                        (wallet_id, f"batch:{result['id']}:final"),
                    ).fetchone()
                    from fundme.push import queue_notification

                    queue_notification(connection, existing_notification[0], wallet_id)
            self._low_balance(
                connection, wallet_id, self._wallet(connection, wallet_id)["available_minor"]
            )
        # Retain the rejected event in the audit trail while refusing its state transition.
        if rejected:
            raise conflict
        return result

    def recent_numbers(self, wallet_id: str) -> list[dict]:
        with self.database.transaction() as connection:
            return [
                dict(row)
                for row in connection.execute(
                    """WITH ranked AS (
                    SELECT r.phone_number, r.name, r.network, r.completed_at,
                        ROW_NUMBER() OVER (
                            PARTITION BY r.phone_number ORDER BY r.completed_at DESC, r.id DESC
                        ) AS rank
                    FROM recharges r JOIN batches b ON b.id = r.batch_id
                    WHERE b.wallet_id = ? AND r.status = 'successful'
                ) SELECT phone_number, name, network FROM ranked WHERE rank = 1
                  ORDER BY completed_at DESC, phone_number LIMIT 4""",
                    (wallet_id,),
                )
            ]

    def receipt(self, wallet_id: str, recharge_id: str) -> dict:
        with self.database.transaction() as connection:
            row = connection.execute(
                """SELECT r.id AS reference, r.batch_id AS batch_reference, r.phone_number,
                          r.name, r.network, r.amount_minor, r.status, r.completed_at, w.is_test
                   FROM recharges r JOIN batches b ON b.id = r.batch_id
                   JOIN wallets w ON w.id = b.wallet_id
                   WHERE r.id = ? AND b.wallet_id = ?""",
                (recharge_id, wallet_id),
            ).fetchone()
            if row is None:
                raise DomainError("recharge_not_found", "Recharge not found.", 404)
            if row["status"] != "successful":
                raise DomainError("receipt_not_ready", "A receipt needs confirmed success.", 409)
            data = dict(row)
            is_test = bool(data.pop("is_test"))
            return {**data, "currency": "NGN", "is_demo": is_test}

    def history(
        self,
        wallet_id: str,
        *,
        limit: int = 20,
        cursor: str | None = None,
        query: str = "",
        status: str = "all",
        network: str = "all",
    ) -> dict:
        """Stable pagination. All recipient filters must match the same recharge."""
        conditions, parameters = self._history_conditions(wallet_id, query, status, network)
        with self.database.transaction() as connection:
            if cursor:
                previous = connection.execute(
                    "SELECT created_at, id FROM batches WHERE wallet_id=? AND id=?",
                    (wallet_id, cursor),
                ).fetchone()
                if not previous:
                    raise DomainError("invalid_cursor", "Refresh your history and try again.")
                conditions.append("(b.created_at < ? OR (b.created_at = ? AND b.id < ?))")
                parameters.extend([previous["created_at"], previous["created_at"], previous["id"]])
            parameters.append(limit + 1)
            rows = connection.execute(
                f"SELECT b.id FROM batches b WHERE {' AND '.join(conditions)} "
                "ORDER BY b.created_at DESC, b.id DESC LIMIT ?",
                parameters,
            ).fetchall()
            items = [self._batch(connection, wallet_id, row["id"]) for row in rows[:limit]]
            return {
                "items": items,
                "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None,
            }

    @staticmethod
    def _history_conditions(wallet_id: str, query: str, status: str, network: str):
        conditions, parameters = ["b.wallet_id = ?"], [wallet_id]
        recipient_filters = ["r.batch_id = b.id"]
        if status != "all":
            recipient_filters.append("r.status = ?")
            parameters.append(status)
        if network != "all":
            recipient_filters.append("r.network = ?")
            parameters.append(network)
        for term in query.strip().lower().split()[:12]:
            literal = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            recipient_filters.append(
                "(LOWER(r.name || ' ' || r.phone_number || ' 0' || SUBSTR(r.phone_number, 5) "
                "|| ' ' || r.network || ' ' || r.status || ' ' || b.created_at) "
                "LIKE ? ESCAPE '\\' OR CAST(r.amount_minor AS TEXT) = ? OR LOWER(b.id) = ?)"
            )
            minor = ""
            if re.fullmatch(r"\d+(?:\.\d{1,2})?", term):
                parts = term.split(".")
                minor = str(
                    int(parts[0]) * 100 + int((parts[1] if len(parts) > 1 else "").ljust(2, "0"))
                )
            parameters.extend([f"%{literal}%", minor, term])
        conditions.append(
            f"EXISTS (SELECT 1 FROM recharges r WHERE {' AND '.join(recipient_filters)})"
        )
        return conditions, parameters

    def preferences(self, wallet_id: str) -> dict:
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT low_balance_threshold_minor, notifications_enabled "
                "FROM wallet_preferences WHERE wallet_id=?",
                (wallet_id,),
            ).fetchone()
            return {"low_balance_threshold_minor": row[0], "notifications_enabled": bool(row[1])}

    def set_preferences(self, wallet_id: str, threshold: int, enabled: bool) -> dict:
        with self.database.transaction(write=True) as connection:
            balance = self._wallet(connection, wallet_id)["available_minor"]
            connection.execute(
                "UPDATE wallet_preferences SET low_balance_threshold_minor=?, "
                "low_balance_armed=?, notifications_enabled=?, updated_at=? WHERE wallet_id=?",
                (
                    threshold,
                    int(threshold > 0 and balance >= threshold),
                    int(enabled),
                    timestamp(),
                    wallet_id,
                ),
            )
        return self.preferences(wallet_id)

    # Track threshold crossings so repeated spending below the threshold does not flood
    # notifications.
    @staticmethod
    def _low_balance(connection: Connection, wallet_id: str, available: int) -> None:
        row = connection.execute(
            "SELECT * FROM wallet_preferences WHERE wallet_id=?", (wallet_id,)
        ).fetchone()
        if not row or row["low_balance_threshold_minor"] == 0:
            return
        armed = available >= row["low_balance_threshold_minor"]
        if row["low_balance_armed"] and not armed and row["notifications_enabled"]:
            notification_id = str(uuid4())
            connection.execute(
                "INSERT INTO notifications (id, wallet_id, kind, created_at, dedupe_key) "
                "VALUES (?, ?, 'low_balance', ?, ?)",
                (notification_id, wallet_id, timestamp(), f"low:{uuid4()}"),
            )
            from fundme.push import queue_notification

            queue_notification(connection, notification_id, wallet_id)
        connection.execute(
            "UPDATE wallet_preferences SET low_balance_armed=? WHERE wallet_id=?",
            (int(armed), wallet_id),
        )

    def notifications(self, wallet_id: str, limit: int = 20, cursor: str | None = None) -> dict:
        with self.database.transaction() as connection:
            parameters, conditions = [wallet_id], "wallet_id=?"
            if cursor:
                row = connection.execute(
                    "SELECT created_at, id FROM notifications WHERE wallet_id=? AND id=?",
                    (wallet_id, cursor),
                ).fetchone()
                if not row:
                    raise DomainError("invalid_cursor", "Refresh notifications and try again.")
                conditions += " AND (created_at < ? OR (created_at = ? AND id < ?))"
                parameters.extend([row["created_at"], row["created_at"], row["id"]])
            parameters.append(limit + 1)
            rows = connection.execute(
                "SELECT id, kind, batch_id, successful_count, failed_count, created_at, read_at "
                f"FROM notifications WHERE {conditions} ORDER BY created_at DESC, id DESC LIMIT ?",
                parameters,
            ).fetchall()
            return {
                "items": [dict(row) for row in rows[:limit]],
                "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None,
            }

    def read_notifications(self, wallet_id: str) -> None:
        with self.database.transaction(write=True) as connection:
            connection.execute(
                "UPDATE notifications SET read_at=? WHERE wallet_id=? AND read_at IS NULL",
                (timestamp(), wallet_id),
            )
