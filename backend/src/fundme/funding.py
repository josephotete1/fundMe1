"""Wallet funding: the only entry point for verified provider credits."""

import json
import re
from uuid import uuid4

from fundme.config import Settings
from fundme.database import Connection, Database
from fundme.domain import DomainError
from fundme.jobs import alert, enqueue, financial_worker_ready
from fundme.providers import DepositProof, EvidenceMismatch, Flutterwave, evidence_hash
from fundme.service import WalletService, timestamp


def funding_restriction(
    connection: Connection, settings: Settings, wallet_mode: str
) -> DomainError | None:
    """Both the dashboard and the creation endpoint consult these checks for new deposits."""
    if not settings.payment_provider:
        return DomainError("funding_unavailable", "Wallet funding is unavailable.", 503)
    if wallet_mode != settings.provider_mode:
        return DomainError("wallet_mode_mismatch", "Funding is unavailable for this wallet.", 409)
    if connection.execute(
        "SELECT 1 FROM operational_flags WHERE name='restore_review' AND value='required'"
    ).fetchone():
        return DomainError(
            "restore_review_required",
            "Wallet funding is paused during payment reconciliation.",
            503,
        )
    if not financial_worker_ready(connection):
        return DomainError("worker_unavailable", "Checkout is temporarily unavailable.", 503)
    return None


class FundingService:
    def __init__(self, database: Database, provider: Flutterwave):
        self.database, self.provider = database, provider

    @staticmethod
    def public(row) -> dict:
        """Select the fields a customer can see when checking a deposit or its history."""
        return {
            key: row[key]
            for key in (
                "id",
                "reference",
                "amount_minor",
                "currency",
                "status",
                "checkout_url",
                "created_at",
                "credited_at",
            )
        }

    def create(self, wallet_id: str, key: str, amount_minor: int, email: str) -> tuple[dict, bool]:
        """Return the payment and whether it was newly created. All amounts are integer kobo."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key):
            raise DomainError("invalid_idempotency_key", "Supply a stable request key.")
        with self.database.transaction(write=True) as connection:
            # A committed request stays retrievable even if the worker has since gone offline.
            prior = connection.execute(
                "SELECT * FROM funding_intents WHERE wallet_id=? AND idempotency_key=?",
                (wallet_id, key),
            ).fetchone()
            if prior:
                if prior["amount_minor"] != amount_minor or prior["email"] != email:
                    raise DomainError(
                        "idempotency_conflict", "This request key belongs to another payment.", 409
                    )
                return self.public(prior), False
            wallet = WalletService._wallet(connection, wallet_id)
            restriction = funding_restriction(
                connection, self.provider.settings, wallet["provider_mode"]
            )
            if restriction:
                raise restriction
            identity, now = str(uuid4()), timestamp()
            connection.execute(
                "INSERT INTO funding_intents (id, wallet_id, idempotency_key, provider, reference, "
                "amount_minor, currency, email, status, created_at) VALUES (?, ?, ?, ?, ?, "
                "?, 'NGN', ?, 'created', ?)",
                (
                    identity,
                    wallet_id,
                    key,
                    self.provider.name,
                    f"fm_dep_{identity.replace('-', '')}",
                    amount_minor,
                    email,
                    now,
                ),
            )
            # Commit the intent and its jobs together so work survives an API restart.
            enqueue(connection, "checkout", identity, f"checkout:{identity}")
            enqueue(connection, "funding_verify", identity, f"funding:{identity}", delay=30)
            row = connection.execute(
                "SELECT * FROM funding_intents WHERE id=?", (identity,)
            ).fetchone()
            return self.public(row), True

    # Include the account's wallet in the query even when the caller knows the deposit ID.
    def get(self, wallet_id: str, identity: str) -> dict:
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM funding_intents WHERE id=? AND wallet_id=?", (identity, wallet_id)
            ).fetchone()
            if row is None:
                raise DomainError("funding_not_found", "Payment not found.", 404)
            return self.public(row)

    def history(self, wallet_id: str, limit: int = 20, cursor: str | None = None) -> dict:
        """Use the last displayed deposit as the cursor. One extra row signals another page."""
        with self.database.transaction() as connection:
            where, values = "wallet_id=?", [wallet_id]
            if cursor:
                row = connection.execute(
                    "SELECT created_at, id FROM funding_intents WHERE wallet_id=? AND id=?",
                    (wallet_id, cursor),
                ).fetchone()
                if not row:
                    raise DomainError("invalid_cursor", "Refresh payments and try again.")
                where += " AND (created_at < ? OR (created_at = ? AND id < ?))"
                values.extend([row["created_at"], row["created_at"], row["id"]])
            rows = connection.execute(
                f"SELECT * FROM funding_intents WHERE {where} "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (*values, limit + 1),
            ).fetchall()
            return {
                "items": [self.public(row) for row in rows[:limit]],
                "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None,
            }

    def credit(self, identity: str, proof: DepositProof) -> bool:
        """Internal only. Credit and its immutable evidence commit together."""
        with self.database.transaction(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM funding_intents WHERE id=?", (identity,)
            ).fetchone()
            if row is None:
                raise EvidenceMismatch("funding_not_found")
            wallet = WalletService._wallet(connection, row["wallet_id"])
            if (
                row["provider"] != proof.provider
                or row["reference"] != proof.reference
                or row["amount_minor"] != proof.amount_minor
                or row["currency"] != proof.currency
                or wallet["provider_mode"] != proof.mode
                or proof.mode != self.provider.settings.provider_mode
            ):
                raise EvidenceMismatch("deposit_details_mismatch")
            # Duplicate verification is expected. Only the original deposit may use this proof.
            previous = connection.execute(
                (
                    "SELECT * FROM verified_deposits WHERE funding_id=? OR (provider=? AND "
                    "transaction_id=?)"
                ),
                (identity, proof.provider, proof.transaction_id),
            ).fetchone()
            if previous:
                if (
                    previous["funding_id"] != identity
                    or previous["transaction_id"] != proof.transaction_id
                ):
                    raise EvidenceMismatch("deposit_already_used")
                return False
            # A valid first verification creates a positive ledger entry for the amount the
            # customer paid.
            entry, now = str(uuid4()), timestamp()
            connection.execute(
                "INSERT INTO ledger_entries VALUES (?, ?, 'deposit_credit', ?, ?, ?)",
                (
                    entry,
                    row["wallet_id"],
                    proof.amount_minor,
                    f"deposit:{proof.provider}:{proof.transaction_id}",
                    now,
                ),
            )
            connection.execute(
                "INSERT INTO verified_deposits VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    proof.provider,
                    proof.transaction_id,
                    identity,
                    entry,
                    proof.reference,
                    proof.amount_minor,
                    proof.evidence_hash,
                    now,
                ),
            )
            connection.execute(
                (
                    "UPDATE funding_intents SET status='credited', provider_transaction_id=?, "
                    "credited_at=? WHERE id=?"
                ),
                (proof.transaction_id, now, identity),
            )
            WalletService._low_balance(
                connection,
                row["wallet_id"],
                WalletService._wallet(connection, row["wallet_id"])["available_minor"],
            )
            return True

    def ingest_webhook(self, raw: bytes, headers) -> dict:
        """Save an authenticated event so the worker can check it with Flutterwave."""
        if not self.provider.authenticate_webhook(raw, headers):
            raise DomainError("invalid_webhook_signature", "Webhook authentication failed.", 401)
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
                raise ValueError
            event_type = payload.get("event") or payload.get("type")
            if not isinstance(event_type, str) or not 1 <= len(event_type) <= 100:
                raise ValueError
            data = payload["data"]
            # Persist only routing fields. No card, bank, or customer details.
            data = {
                key: str(data[key])[:200]
                for key in ("id", "tx_ref", "reference", "customer_reference", "status", "flw_ref")
                if key in data and isinstance(data[key], (str, int))
            }
            event_id = payload.get("id")
            key = (
                str(event_id)
                if event_id is not None
                else evidence_hash({"event": event_type, "data": data})
            )
            if not 1 <= len(key) <= 200:
                raise ValueError
        except (ValueError, TypeError):
            raise DomainError("invalid_webhook", "Invalid webhook payload.") from None
        import hashlib

        body_hash = hashlib.sha256(raw).hexdigest()
        with self.database.transaction(write=True) as connection:
            existing = connection.execute(
                "SELECT body_hash FROM webhook_inbox WHERE provider='flutterwave' AND event_key=?",
                (key,),
            ).fetchone()
            if existing:
                if existing[0] != body_hash and event_id is not None:
                    alert(
                        connection,
                        "webhook_conflict",
                        key,
                        "An authenticated event ID arrived with different content.",
                    )
                return {"received": True}
            identity = str(uuid4())
            connection.execute(
                "INSERT INTO webhook_inbox VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    identity,
                    "flutterwave",
                    key,
                    event_type,
                    json.dumps(data),
                    body_hash,
                    timestamp(),
                ),
            )
            enqueue(connection, "webhook", identity, f"webhook:{identity}")
        return {"received": True}
