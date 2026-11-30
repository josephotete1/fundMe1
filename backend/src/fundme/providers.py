"""Provider contracts. Only this adapter interprets Flutterwave API responses.

Contracts checked against Flutterwave v3 reference documentation, November 2026.
Use hosted checkout: card details never pass through fundMe.
"""

import base64
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, urlparse

import httpx

from fundme.config import Settings
from fundme.domain import Outcome, normalize_phone_number


class ProviderUnavailable(Exception):
    """An unknown/retryable outcome. Never treat this as a financial failure."""


class EvidenceMismatch(Exception):
    """Provider evidence does not match the operation we authorized."""


def evidence_hash(data: dict) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


# Convert the provider's decimal amount to integer kobo for comparison with the ledger.
def minor_units(value) -> int:
    try:
        amount = Decimal(str(value)) * 100
        if (
            not amount.is_finite()
            or amount != amount.to_integral_value()
            or amount < 0
            or amount > 10**15
        ):
            raise ValueError
        return int(amount)
    except (InvalidOperation, ValueError, TypeError):
        raise EvidenceMismatch("invalid_provider_amount") from None


@dataclass(frozen=True)
class DepositProof:
    provider: str
    mode: str
    transaction_id: str
    reference: str
    amount_minor: int
    currency: str
    evidence_hash: str


@dataclass(frozen=True)
class AirtimeProof:
    reference: str
    outcome: Outcome
    evidence_hash: str


class Flutterwave:
    name = "flutterwave"

    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self.client = httpx.Client(
            base_url="https://api.flutterwave.com/v3/",
            headers={"Authorization": f"Bearer {settings.flutterwave_secret_key}"},
            timeout=httpx.Timeout(20, connect=5),
            follow_redirects=False,
            transport=transport,
        )

    def close(self):
        self.client.close()

    def request(self, method: str, path: str, **kwargs) -> dict:
        try:
            response = self.client.request(method, path, **kwargs)
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict) or body.get("status") != "success":
                raise ProviderUnavailable("provider_did_not_confirm")
            return body
        except (httpx.HTTPError, ValueError):
            # Provider bodies may include customer data or secrets. Never log them.
            raise ProviderUnavailable("provider_unavailable") from None

    # Send the merchant reference and fixed return URL to obtain the customer's hosted checkout
    # link.
    def create_checkout(self, intent: dict, customer: dict) -> str:
        body = self.request(
            "POST",
            "payments",
            json={
                "tx_ref": intent["reference"],
                "amount": str(Decimal(intent["amount_minor"]) / 100),
                "currency": "NGN",
                "redirect_url": self.settings.public_api_url + "/v1/payments/return",
                "customer": {
                    "email": intent["email"],
                    "name": customer["name"],
                    "phonenumber": customer["phone_number"],
                },
                "customizations": {"title": "fundMe", "description": "Add money to your wallet"},
                "configurations": {"session_duration": 30, "max_retry_attempt": 5},
            },
        )
        link = (body.get("data") or {}).get("link", "")
        parsed = urlparse(link)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "checkout.flutterwave.com"
            or parsed.username
            or parsed.password
            or parsed.port not in {None, 443}
        ):
            raise EvidenceMismatch("invalid_checkout_url")
        return link

    # Retrieve provider evidence and match it to the expected reference, merchant, currency and
    # amount.
    def verify_deposit(
        self, intent: dict, transaction_id: str | None = None
    ) -> DepositProof | None:
        if transaction_id:
            if not re.fullmatch(r"[0-9]{1,24}", transaction_id):
                raise EvidenceMismatch("invalid_transaction_id")
            body = self.request("GET", f"transactions/{transaction_id}/verify")
        else:
            body = self.request(
                "GET", "transactions/verify_by_reference", params={"tx_ref": intent["reference"]}
            )
        data = body.get("data")
        if not isinstance(data, dict):
            raise ProviderUnavailable("verification_incomplete")
        if data.get("tx_ref") != intent["reference"] or data.get("currency") != intent["currency"]:
            raise EvidenceMismatch("deposit_reference_or_currency_mismatch")
        if (
            self.settings.flutterwave_account_id
            and str(data.get("account_id")) != self.settings.flutterwave_account_id
        ):
            raise EvidenceMismatch("deposit_merchant_mismatch")
        if transaction_id and str(data.get("id")) != transaction_id:
            raise EvidenceMismatch("deposit_id_mismatch")
        if data.get("status") != "successful":
            # A failed checkout attempt may be followed by a successful retry.
            return None
        if minor_units(data.get("amount")) != intent["amount_minor"]:
            # Overpayments are held for reconciliation, never silently discarded.
            raise EvidenceMismatch("deposit_amount_mismatch")
        provider_id = str(data.get("id", ""))
        if not re.fullmatch(r"[0-9]{1,24}", provider_id):
            raise EvidenceMismatch("invalid_transaction_id")
        return DepositProof(
            self.name,
            self.settings.provider_mode,
            provider_id,
            intent["reference"],
            intent["amount_minor"],
            intent["currency"],
            evidence_hash(data),
        )

    def dispatch_airtime(self, item: dict, reference: str) -> str | None:
        mapping = self.settings.flutterwave_airtime_billers.get(item["network"])
        if not mapping:
            raise EvidenceMismatch("airtime_network_unavailable")
        body = self.request(
            "POST",
            f"billers/{mapping['biller_code']}/items/{mapping['item_code']}/payment",
            json={
                "country": "NG",
                "customer_id": item["phone_number"],
                # Bills require a JSON number; accounting and proof checks stay
                # in integer kobo. The permitted range has at most two decimals.
                "amount": item["amount_minor"] / 100,
                "reference": reference,
                "callback_url": self.settings.public_api_url + "/v1/webhooks/flutterwave",
            },
        )
        # Acceptance alone is not proof of delivery. Always query verbose status.
        data = body.get("data") or {}
        value = data.get("tx_ref")
        if value and isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,160}", value):
            return value
        return None

    # Inspect the detailed provider result before settling a recipient's airtime reservation.
    def verify_airtime(
        self, item: dict, reference: str, provider_reference: str | None = None
    ) -> AirtimeProof | None:
        if provider_reference is None:
            # A lost POST response leaves only our reference. The history API
            # supports this exact filter; resolve the provider tx_ref before
            # asking the verbose status endpoint. An empty list never permits
            # another purchase POST.
            provider_reference = self.find_airtime_reference(reference)
            if not provider_reference:
                return None
        body = self.request(
            "GET", f"bills/{quote(provider_reference or reference, safe='')}", params={"verbose": 1}
        )
        data = body.get("data")
        if not isinstance(data, dict):
            return None
        # The top-level status describes the API request, not airtime delivery.
        state = data.get("status")
        if state not in {"successful", "failed"}:
            return None
        try:
            phone = normalize_phone_number(str(data.get("customer_id", "")))
        except Exception:
            raise EvidenceMismatch("airtime_customer_missing") from None
        if (
            data.get("customer_reference") != reference
            or data.get("currency") != "NGN"
            or data.get("country") != "NG"
            or phone != item["phone_number"]
            or minor_units(data.get("amount")) != item["amount_minor"]
            or data.get("product") != "AIRTIME"
        ):
            raise EvidenceMismatch("airtime_details_mismatch")
        if provider_reference and data.get("tx_ref") != provider_reference:
            raise EvidenceMismatch("airtime_reference_mismatch")
        if data.get("network") and data["network"].upper() != item["network"]:
            raise EvidenceMismatch("airtime_network_mismatch")
        return AirtimeProof(reference, Outcome(state), evidence_hash(data))

    def find_airtime_reference(self, reference: str) -> str | None:
        # History defaults to Successful. Search failures/reversals explicitly,
        # and inspect every returned page before trusting a unique match.
        matches: set[str] = set()
        deadline = time.monotonic() + 45
        for status in ("Successful", "Failed", "Reversed"):
            for page in range(1, 11):
                if time.monotonic() > deadline:
                    raise ProviderUnavailable("airtime_history_timeout")
                history = self.request(
                    "GET",
                    "bills/history",
                    params={
                        "reference": reference,
                        "country": "NG",
                        "category": "AIRTIME",
                        "status": status,
                        "page": page,
                        "limit": 100,
                    },
                )
                entries = history.get("data")
                if not isinstance(entries, list):
                    raise ProviderUnavailable("airtime_history_incomplete")
                for entry in entries:
                    if (
                        not isinstance(entry, dict)
                        or entry.get("customer_reference", entry.get("reference")) != reference
                    ):
                        continue
                    if status == "Reversed" or str(entry.get("status", "")).lower() == "reversed":
                        raise EvidenceMismatch("airtime_reversal_requires_review")
                    value = entry.get("tx_ref")
                    if not isinstance(value, str) or not re.fullmatch(
                        r"[A-Za-z0-9_-]{1,160}", value
                    ):
                        raise EvidenceMismatch("airtime_reference_missing")
                    matches.add(value)
                    if len(matches) > 1:
                        raise EvidenceMismatch("multiple_airtime_transactions")
                meta = history.get("meta") or {}
                info = meta.get("page_info", {}) if isinstance(meta, dict) else {}
                total_pages = info.get("total_pages") if isinstance(info, dict) else None
                if total_pages is None:
                    if len(entries) >= 100:
                        raise ProviderUnavailable("airtime_history_pagination_missing")
                    break
                if type(total_pages) is not int or total_pages < 0:
                    raise ProviderUnavailable("airtime_history_pagination_invalid")
                if total_pages > 10:
                    raise EvidenceMismatch("airtime_history_requires_review")
                if page >= total_pages:
                    break
        return next(iter(matches), None)

    # Use the authentication scheme configured for this merchant's webhook feed.
    def authenticate_webhook(self, raw: bytes, headers) -> bool:
        secret = self.settings.flutterwave_webhook_secret
        if not secret:
            return False
        if self.settings.flutterwave_webhook_mode == "hmac_sha256":
            expected = base64.b64encode(
                hmac.new(secret.encode(), raw, hashlib.sha256).digest()
            ).decode()
            received = headers.get("flutterwave-signature", "")
        else:
            # v3 documents verif-hash; v4 documents body HMAC. No automatic
            # downgrade between the two schemes is permitted.
            expected, received = secret, headers.get("verif-hash", "")
        return isinstance(received, str) and hmac.compare_digest(
            expected.encode(), received.encode()
        )
