"""Run durable dispatch, webhook processing, reconciliation, and notifications.

Start with: python -m fundme.worker. Jobs never rely on FastAPI background tasks.
"""

import argparse
import json
import logging
import signal
import time

from fundme.config import Settings
from fundme.database import Database
from fundme.domain import DomainError
from fundme.funding import FundingService
from fundme.jobs import JobQueue, alert, enqueue
from fundme.providers import EvidenceMismatch, Flutterwave, ProviderUnavailable
from fundme.service import WalletService, timestamp

logger = logging.getLogger("fundme.worker")


class Worker:
    def __init__(self, database: Database, settings: Settings, provider: Flutterwave | None = None):
        self.database, self.settings = database, settings
        self.provider = provider or Flutterwave(settings)
        self.queue = JobQueue(database)
        self.funding = FundingService(database, self.provider)
        self.wallets = WalletService(database)

    def run_once(self) -> bool:
        """Record a heartbeat and handle one queued job. False means the queue had no due work."""
        self.queue.heartbeat("financial")
        job = self.queue.claim()
        if job is None:
            return False
        try:
            handlers = {
                "checkout": self.checkout,
                "funding_verify": self.verify_funding,
                "airtime": self.airtime,
                "webhook": self.webhook,
            }
            if job["kind"] in {"push", "push_receipt"}:
                from fundme.push import PushService

                retry = PushService(self.database, self.settings).process(job)
            elif job["kind"] in handlers:
                retry = handlers[job["kind"]](job)
            else:
                raise EvidenceMismatch("unsupported_job_kind")
            self.queue.finish(job, retry=retry)
        except EvidenceMismatch as error:
            self.queue.finish(job, review=True, error=str(error))
            logger.warning("Job requires review kind=%s id=%s", job["kind"], job["id"])
        except DomainError as error:
            self.queue.finish(job, review=True, error=error.code)
        except Exception:
            # Retain both the reservation and the job on transport/process errors.
            # No exception payloads: HTTP library errors may contain secrets.
            self.queue.finish(
                job,
                retry=min(3600, 5 * 2 ** min(job["attempts"], 9)),
                error="processing_unavailable",
            )
            logger.warning(
                "Job deferred kind=%s id=%s attempt=%s", job["kind"], job["id"], job["attempts"]
            )
        if job["attempts"] >= 12:
            with self.database.transaction(write=True) as connection:
                alert(
                    connection,
                    "processing_delayed",
                    job["aggregate_id"],
                    "Repeated reconciliation attempts need investigation.",
                )
        return True

    def _funding_row(self, identity: str) -> dict:
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM funding_intents WHERE id=?", (identity,)
            ).fetchone()
            if not row:
                raise EvidenceMismatch("funding_not_found")
            return dict(row)

    def checkout(self, job: dict) -> int | None:
        """Ask Flutterwave for a hosted link, then save it if this worker still owns the job."""
        if not self.settings.payment_provider:
            raise ProviderUnavailable("payment_provider_disabled")
        row = self._funding_row(job["aggregate_id"])
        if row["checkout_url"] or row["status"] == "credited":
            return None
        with self.database.transaction() as connection:
            account = connection.execute(
                "SELECT name, phone_number FROM accounts WHERE id=?", (row["wallet_id"],)
            ).fetchone()
            wallet = self.wallets._wallet(connection, row["wallet_id"])
        if wallet["provider_mode"] != self.settings.provider_mode:
            raise EvidenceMismatch("wallet_mode_mismatch")
        link = self.provider.create_checkout(row, dict(account))
        with self.database.transaction(write=True) as connection:
            if self.queue.owns(connection, job):
                connection.execute(
                    (
                        "UPDATE funding_intents SET checkout_url=?, status=CASE WHEN "
                        "status='created' THEN 'pending' ELSE status END WHERE id=?"
                    ),
                    (link, row["id"]),
                )
        return None

    def verify_funding(self, job: dict) -> int | None:
        """Credit a verified deposit or return the delay in seconds before the next status check."""
        if not self.settings.payment_provider:
            raise ProviderUnavailable("payment_provider_disabled")
        row = self._funding_row(job["aggregate_id"])
        payload = json.loads(job["payload"])
        supplied_id = payload.get("transaction_id")
        if row["status"] == "credited" and (
            not supplied_id or supplied_id == row["provider_transaction_id"]
        ):
            return None
        proof = self.provider.verify_deposit(row, supplied_id)
        if proof:
            self.funding.credit(row["id"], proof)
            return None
        return min(3600, 30 * max(1, job["attempts"]))

    # Record the dispatch attempt before the network call so a restart can recover the provider
    # result.
    def airtime(self, job: dict) -> int | None:
        if not self.settings.airtime_provider:
            raise ProviderUnavailable("airtime_provider_disabled")
        with self.database.transaction(write=True) as connection:
            row = connection.execute(
                "SELECT d.*, r.status, r.phone_number, r.network, r.amount_minor, "
                "b.wallet_id, w.provider_mode "
                "FROM provider_dispatches d JOIN recharges r ON r.id=d.recharge_id "
                "JOIN batches b ON b.id=r.batch_id JOIN wallets w ON w.id=b.wallet_id "
                "WHERE d.recharge_id=?",
                (job["aggregate_id"],),
            ).fetchone()
            if not row:
                raise EvidenceMismatch("dispatch_not_found")
            row = dict(row)
            if row["status"] != "pending":
                return None
            if (
                row["provider_mode"] != self.settings.provider_mode
                or row["provider"] != self.settings.airtime_provider
            ):
                raise EvidenceMismatch("wallet_mode_mismatch")
            restore_review = connection.execute(
                "SELECT 1 FROM operational_flags WHERE name='restore_review' AND value='required'"
            ).fetchone()
            send = (
                row["started_at"] is None
                and not restore_review
                and self.queue.owns(connection, job)
            )
            if send:
                if row["network"] not in self.settings.flutterwave_airtime_billers:
                    raise EvidenceMismatch("airtime_network_unavailable")
                # Commit before sending. After a crash, query status; never
                # repeat a possibly accepted purchase without provider proof.
                connection.execute(
                    "UPDATE provider_dispatches SET started_at=? WHERE recharge_id=?",
                    (timestamp(), row["recharge_id"]),
                )
        if send:
            provider_reference = self.provider.dispatch_airtime(row, row["reference"])
            if provider_reference:
                with self.database.transaction(write=True) as connection:
                    connection.execute(
                        (
                            "UPDATE provider_dispatches SET "
                            "provider_reference=COALESCE(provider_reference, ?) WHERE "
                            "recharge_id=?"
                        ),
                        (provider_reference, row["recharge_id"]),
                    )
                row["provider_reference"] = provider_reference
        proof = self.provider.verify_airtime(row, row["reference"], row["provider_reference"])
        with self.database.transaction(write=True) as connection:
            connection.execute(
                "UPDATE provider_dispatches SET checked_at=?, "
                "evidence_hash=COALESCE(?, evidence_hash) WHERE recharge_id=?",
                (timestamp(), proof.evidence_hash if proof else None, row["recharge_id"]),
            )
        if proof:
            self.wallets.record_verified_outcome(
                row["wallet_id"],
                row["recharge_id"],
                provider=self.settings.airtime_provider,
                event_id=f"{row['reference']}:{proof.outcome}",
                outcome=proof.outcome,
            )
            return None
        return min(1800, 15 * max(1, job["attempts"]))

    # Match the stored event to a deposit or recharge and arrange the appropriate verification.
    def webhook(self, job: dict) -> int | None:
        with self.database.transaction(write=True) as connection:
            event = connection.execute(
                "SELECT * FROM webhook_inbox WHERE id=?", (job["aggregate_id"],)
            ).fetchone()
            data = json.loads(event["payload"])
            if event["event_type"] == "charge.completed":
                row = connection.execute(
                    "SELECT id FROM funding_intents WHERE reference=?", (data.get("tx_ref", ""),)
                ).fetchone()
                if row:
                    enqueue(
                        connection,
                        "funding_verify",
                        row["id"],
                        f"webhook-verify:{event['id']}",
                        payload={"transaction_id": data.get("id")},
                    )
                else:
                    alert(
                        connection,
                        "unmatched_deposit",
                        event["id"],
                        "An authenticated payment event has no matching funding intent.",
                    )
            elif "bill" in event["event_type"].lower():
                values = [
                    data.get(k, "")
                    for k in ("reference", "customer_reference", "tx_ref", "flw_ref")
                ]
                rows = connection.execute(
                    (
                        "SELECT recharge_id FROM provider_dispatches WHERE reference IN (?, ?, "
                        "?, ?) OR provider_reference IN (?, ?, ?, ?)"
                    ),
                    (*values, *values),
                ).fetchall()
                for row in rows:
                    enqueue(
                        connection,
                        "airtime",
                        row["recharge_id"],
                        f"webhook-airtime:{event['id']}:{row['recharge_id']}",
                    )
                if not rows:
                    alert(
                        connection,
                        "unmatched_airtime",
                        event["id"],
                        "An authenticated bill event has no matching dispatch.",
                    )
            elif any(
                word in event["event_type"].lower() for word in ("chargeback", "refund", "reversal")
            ):
                row = connection.execute(
                    (
                        "SELECT wallet_id FROM funding_intents WHERE reference=? OR "
                        "provider_transaction_id=?"
                    ),
                    (data.get("tx_ref", ""), data.get("id", "")),
                ).fetchone()
                alert(
                    connection,
                    "payment_dispute",
                    row["wallet_id"] if row else event["id"],
                    "Review the authenticated provider reversal/dispute before further spending.",
                    event_id=event["id"],
                )
            else:
                alert(
                    connection,
                    "unsupported_webhook",
                    event["id"],
                    "Review this provider event type; no financial value was changed.",
                )
        return None


# Keep claiming due jobs until the host asks this worker to shut down.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.from_environment()
    database = Database.from_settings(settings)
    if settings.environment == "production":
        database.check_schema()
    else:
        database.initialize()
    worker = Worker(database, settings)
    stopped = False

    def stop(*_):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while not stopped:
            processed = worker.run_once()
            if args.once:
                break
            if not processed:
                time.sleep(1)
    finally:
        worker.provider.close()


if __name__ == "__main__":
    main()
