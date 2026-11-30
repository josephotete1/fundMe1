"""Privacy-safe Expo push delivery with durable tickets and receipt checks."""

import hashlib
import json
import re

import httpx

from fundme.config import Settings
from fundme.database import Connection, Database
from fundme.domain import DomainError
from fundme.jobs import enqueue
from fundme.providers import ProviderUnavailable
from fundme.service import timestamp


# Find the wallet's active registered devices and enqueue a delivery for each eligible token.
def queue_notification(connection: Connection, identity: str, wallet_id: str) -> None:
    rows = connection.execute(
        "SELECT p.token_hash FROM push_tokens p JOIN devices d ON d.account_id=p.account_id"
        " AND d.device_id=p.device_id "
        "JOIN accounts a ON a.id=p.account_id WHERE p.account_id=? AND p.revoked_at IS NULL"
        " AND d.revoked_at IS NULL AND a.active_device_id=p.device_id",
        (wallet_id,),
    ).fetchall()
    for row in rows:
        token = row["token_hash"]
        connection.execute(
            (
                "INSERT INTO push_deliveries(notification_id, token_hash) VALUES (?, ?) ON "
                "CONFLICT(notification_id, token_hash) DO NOTHING"
            ),
            (identity, token),
        )
        enqueue(
            connection, "push", identity, f"push:{identity}:{token}", payload={"token_hash": token}
        )


class PushService:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
    ):
        self.database, self.settings, self.transport = database, settings, transport

    def register(self, user, token: str) -> dict:
        if not self.settings.push_enabled:
            raise DomainError("push_unavailable", "Push notifications are unavailable.", 503)
        if not re.fullmatch(r"(?:Expo|Exponent)PushToken\[[A-Za-z0-9_-]{10,200}\]", token):
            raise DomainError("invalid_push_token", "The device notification token is invalid.")
        digest = hashlib.sha256(token.encode()).hexdigest()
        from fundme.auth import AuthService

        with self.database.transaction(write=True) as connection:
            AuthService.assert_active(connection, user)
            connection.execute(
                "UPDATE push_tokens SET revoked_at=? WHERE account_id=? AND device_id=?",
                (timestamp(), user.account_id, user.device_id),
            )
            connection.execute(
                (
                    "INSERT INTO push_tokens VALUES (?, ?, ?, ?, ?, NULL) ON "
                    "CONFLICT(token_hash) DO UPDATE SET account_id=excluded.account_id, "
                    "device_id=excluded.device_id, token=excluded.token, "
                    "updated_at=excluded.updated_at, revoked_at=NULL"
                ),
                (digest, user.account_id, user.device_id, token, timestamp()),
            )
        return {"registered": True}

    def _request(self, path: str, payload: dict) -> dict:
        headers = (
            {"Authorization": f"Bearer {self.settings.expo_access_token}"}
            if self.settings.expo_access_token
            else {}
        )
        try:
            with httpx.Client(timeout=15, transport=self.transport) as client:
                response = client.post(
                    "https://exp.host/--/api/v2/push/" + path, json=payload, headers=headers
                )
                response.raise_for_status()
                body = response.json()
                if not isinstance(body, dict) or "data" not in body:
                    raise ValueError
                return body["data"]
        except (httpx.HTTPError, ValueError):
            raise ProviderUnavailable("push_delivery_unavailable") from None

    # Expo accepts a message first and reports its receipt later. Separate jobs track these
    # stages.
    def process(self, job: dict) -> int | None:
        if not self.settings.push_enabled:
            return 300
        token_hash = json.loads(job["payload"])["token_hash"]
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT p.token, p.revoked_at, d.status, d.ticket_id, n.wallet_id, "
                "pref.notifications_enabled, "
                "device.revoked_at AS device_revoked, a.active_device_id, p.device_id "
                "FROM push_deliveries d JOIN push_tokens p ON p.token_hash=d.token_hash "
                "JOIN notifications n ON n.id=d.notification_id JOIN wallet_preferences "
                "pref ON pref.wallet_id=n.wallet_id "
                "JOIN accounts a ON a.id=p.account_id JOIN devices device ON "
                "device.account_id=p.account_id AND device.device_id=p.device_id "
                "WHERE d.notification_id=? AND d.token_hash=? AND p.account_id=n.wallet_id",
                (job["aggregate_id"], token_hash),
            ).fetchone()
        if not row or row["status"] in {"delivered", "failed"}:
            return None
        if (
            row["revoked_at"]
            or row["device_revoked"]
            or not row["notifications_enabled"]
            or row["active_device_id"] != row["device_id"]
        ):
            self._update(job, token_hash, "failed", "notifications_disabled")
            return None
        if row["ticket_id"]:
            data = self._request("getReceipts", {"ids": [row["ticket_id"]]})
            receipt = data.get(row["ticket_id"])
            if not receipt:
                if job["attempts"] > 96:
                    self._update(job, token_hash, "failed", "receipt_expired")
                    return None
                return 900
            if receipt.get("status") == "ok":
                self._update(job, token_hash, "delivered")
                return None
            return self._error(job, token_hash, receipt)
        data = self._request(
            "send",
            {
                "to": row["token"],
                "title": "fundMe",
                "body": "You have an account update. Open fundMe to view it.",
                "data": {"notification_id": job["aggregate_id"]},
                "sound": "default",
                "channelId": "account-updates",
                "ttl": 3600,
            },
        )
        if data.get("status") == "ok" and data.get("id"):
            with self.database.transaction(write=True) as connection:
                connection.execute(
                    (
                        "UPDATE push_deliveries SET ticket_id=?, status='sent' WHERE "
                        "notification_id=? AND token_hash=?"
                    ),
                    (data["id"], job["aggregate_id"], token_hash),
                )
            return 900
        return self._error(job, token_hash, data)

    def _error(self, job: dict, token_hash: str, data: dict) -> int | None:
        code = (data.get("details") or {}).get("error", "push_rejected")
        if code == "MessageRateExceeded":
            return 60
        if code == "DeviceNotRegistered":
            with self.database.transaction(write=True) as connection:
                connection.execute(
                    "UPDATE push_tokens SET revoked_at=? WHERE token_hash=?",
                    (timestamp(), token_hash),
                )
        self._update(
            job,
            token_hash,
            "failed",
            code
            if code in {"DeviceNotRegistered", "InvalidCredentials", "MessageTooBig"}
            else "push_rejected",
        )
        return None

    def _update(self, job: dict, token_hash: str, status: str, code: str | None = None):
        with self.database.transaction(write=True) as connection:
            connection.execute(
                (
                    "UPDATE push_deliveries SET status=?, error_code=? WHERE notification_id=? "
                    "AND token_hash=?"
                ),
                (status, code, job["aggregate_id"], token_hash),
            )
