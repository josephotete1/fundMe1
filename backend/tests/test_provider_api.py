import json
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient
from financial_support import provider_for

from fundme.api import create_app
from fundme.auth import AuthService
from fundme.config import Settings
from fundme.database import Database
from fundme.domain import DomainError
from fundme.funding import FundingService
from fundme.worker import Worker


def test_checkout_callback_and_webhook_credit_only_after_server_verification(
    production_database, provider_settings
):
    database = production_database
    settings = replace(
        provider_settings,
        database_url=database.url,
        database_path=database.path or provider_settings.database_path,
    )
    state = {"paid": False, "reference": ""}
    calls = []

    def transport(request):
        calls.append((request.method, request.url.path))
        if request.url.path == "/v3/payments":
            payload = json.loads(request.content)
            assert payload["tx_ref"] == state["reference"]
            assert payload["amount"] == "200"
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {"link": "https://checkout.flutterwave.com/v3/hosted/pay/contract"},
                },
            )
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "id": 777,
                    "tx_ref": state["reference"],
                    "currency": "NGN",
                    "amount": "200.00",
                    "status": "successful" if state["paid"] else "pending",
                },
            },
        )

    provider = provider_for(settings, transport)
    try:
        with TestClient(create_app(settings), base_url="https://api.fundme.example") as client:
            assert client.get("/v1/wallet").status_code == 401
            challenge = client.post(
                "/v1/auth/request-code",
                json={
                    "phone_number": "08031234567",
                    "email": "Ada@Example.com",
                    "purpose": "register",
                },
            ).json()["challenge_id"]
            with database.transaction() as connection:
                assert connection.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
                assert connection.execute("SELECT COUNT(*) FROM wallets").fetchone()[0] == 0
            result = client.post(
                "/v1/auth/verify-code",
                json={
                    "challenge_id": challenge,
                    "code": "246810",
                    "pin": "583196",
                    "name": "Ada",
                    "device_id": "contract_device_12345",
                    "device_name": "Contract test",
                },
            )
            assert result.status_code == 200
            assert result.json()["account"]["email"] == "ada@example.com"
            client.headers["Authorization"] = "Bearer " + result.json()["token"]
            assert client.get("/v1/wallet").json()["available_minor"] == 0
            client.app.state.funding_service = FundingService(database, provider)
            worker = Worker(database, settings, provider)
            request = {"amount_minor": 20_000, "email": "ada@example.com"}
            headers = {"Idempotency-Key": "checkout_contract_key_123"}
            assert client.get("/v1/config").json()["funding_available"] is False
            rejected = client.post("/v1/funding", json=request, headers=headers)
            assert rejected.status_code == 503
            assert rejected.json()["error"]["code"] == "worker_unavailable"
            assert not worker.run_once()
            assert client.get("/v1/config").json()["funding_available"] is True
            first = client.post("/v1/funding", json=request, headers=headers)
            assert first.status_code == 201
            intent = first.json()
            state["reference"] = intent["reference"]
            with database.transaction(write=True) as connection:
                connection.execute("UPDATE worker_heartbeats SET seen_at=0")
            assert (
                client.get("/v1/config").json()["funding_unavailable_reason"]
                == "worker_unavailable"
            )
            assert client.post("/v1/funding", json=request, headers=headers).status_code == 200
            assert client.get("/v1/funding").json()["items"][0]["id"] == intent["id"]
            worker.queue.heartbeat("financial")
            with database.transaction(write=True) as connection:
                connection.execute(
                    "INSERT INTO operational_flags VALUES ('restore_review', 'required', ?)",
                    (intent["created_at"],),
                )
            assert (
                client.get("/v1/config").json()["funding_unavailable_reason"]
                == "restore_review_required"
            )
            blocked = client.post(
                "/v1/funding",
                json=request,
                headers={"Idempotency-Key": "blocked_checkout_contract"},
            )
            assert blocked.json()["error"]["code"] == "restore_review_required"
            with database.transaction(write=True) as connection:
                connection.execute("DELETE FROM operational_flags WHERE name='restore_review'")
            assert (
                client.post(
                    "/v1/funding", json={**request, "amount_minor": 21_000}, headers=headers
                ).status_code
                == 409
            )
            assert client.get("/v1/wallet").json()["balance_minor"] == 0
            assert worker.run_once()
            assert client.get(f"/v1/funding/{intent['id']}").json()["checkout_url"]
            returned = client.get(
                "/v1/payments/return",
                params={
                    "tx_ref": intent["reference"],
                    "transaction_id": "777",
                    "redirect": "https://evil.example",
                },
                follow_redirects=False,
            )
            assert returned.status_code == 303
            assert returned.headers["location"] == "https://fundme.example?payment_return=1"
            assert worker.run_once()
            assert client.get("/v1/wallet").json()["balance_minor"] == 0

            body = json.dumps(
                {
                    "event": "charge.completed",
                    "data": {
                        "id": 777,
                        "tx_ref": intent["reference"],
                        "status": "successful",
                        "card": {"last_4digits": "1234"},
                    },
                }
            ).encode()
            assert client.post("/v1/webhooks/flutterwave", content=body).status_code == 401
            webhook_headers = {"verif-hash": settings.flutterwave_webhook_secret}
            assert (
                client.post(
                    "/v1/webhooks/flutterwave", content=body, headers=webhook_headers
                ).status_code
                == 200
            )
            # Even an authenticated success webhook cannot itself credit the wallet.
            assert client.get("/v1/wallet").json()["balance_minor"] == 0
            # Only now does the test provider return successful verification. The earlier
            # webhook could not credit the wallet.
            state["paid"] = True
            for _ in range(5):
                if not worker.run_once():
                    break
            assert client.get("/v1/wallet").json()["balance_minor"] == 20_000
            wallet = client.get("/v1/wallet").json()
            assert all(
                type(wallet[key]) is int
                for key in ("balance_minor", "reserved_minor", "available_minor")
            )
            assert (
                client.get(
                    "/v1/funding/lookup", params={"idempotency_key": headers["Idempotency-Key"]}
                ).json()["status"]
                == "credited"
            )
            assert (
                client.post(
                    "/v1/webhooks/flutterwave", content=body, headers=webhook_headers
                ).status_code
                == 200
            )
            assert client.get("/v1/activity").json()["items"][0]["kind"] == "deposit"
            with database.transaction() as connection:
                assert connection.execute("SELECT COUNT(*) FROM ledger_entries").fetchone()[0] == 1
                assert connection.execute("SELECT COUNT(*) FROM ledger_postings").fetchone()[0] == 2
                assert (
                    "card"
                    not in connection.execute("SELECT payload FROM webhook_inbox").fetchone()[0]
                )
            assert sum(method == "POST" for method, _ in calls) == 1
    finally:
        provider.close()


def test_bill_history_searches_failed_pages_and_still_requires_verbose_proof(provider_settings):
    reference, checked = "fm_airtime_reference", []

    def transport(request):
        if request.url.path.endswith("/history"):
            status, page = request.url.params["status"], int(request.url.params["page"])
            checked.append((status, page))
            entries = (
                [{"customer_reference": reference, "tx_ref": "provider_failed"}]
                if status == "Failed" and page == 2
                else []
            )
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": entries,
                    "meta": {"page_info": {"total_pages": 2 if status == "Failed" else 1}},
                },
            )
        assert request.url.params["verbose"] == "1"
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "status": "failed",
                    "customer_reference": reference,
                    "tx_ref": "provider_failed",
                    "customer_id": "08031234567",
                    "currency": "NGN",
                    "country": "NG",
                    "amount": "100.00",
                    "product": "AIRTIME",
                },
            },
        )

    provider = provider_for(provider_settings, transport)
    try:
        proof = provider.verify_airtime(
            {"phone_number": "+2348031234567", "amount_minor": 10_000, "network": "MTN"}, reference
        )
        assert proof.outcome == "failed"
        assert checked == [("Successful", 1), ("Failed", 1), ("Failed", 2), ("Reversed", 1)]
    finally:
        provider.close()


@pytest.mark.parametrize("reply", ["accepted", "declined", "malformed", "timeout"])
def test_sms_acceptance_contract_and_failed_challenge_revocation(tmp_path, monkeypatch, reply):
    settings = Settings(
        environment="test",
        auth_secret="sms-contract-secret-" * 3,
        termii_api_key="termii-contract-fixture",
    )
    database = Database(tmp_path / "sms.sqlite3")
    database.initialize()
    auth = AuthService(database, settings)

    def send(url, *, timeout, json):
        assert url == "https://api.ng.termii.com/api/sms/send"
        assert json["to"] == "2348031234567" and json["channel"] == "generic"
        assert timeout == 12 and "fundMe" in json["sms"]
        if reply == "timeout":
            raise httpx.ReadTimeout("transport failed")
        return httpx.Response(
            200,
            json={"message_id": "accepted-contract-id"}
            if reply == "accepted"
            else []
            if reply == "malformed"
            else {"message": "not accepted"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr("fundme.auth.httpx.post", send)
    if reply == "accepted":
        result = auth.request_code("08031234567", "register", "127.0.0.1")
        assert result["delivery"] == "sms" and "code" not in result
    else:
        with pytest.raises(DomainError) as error:
            auth.request_code("08031234567", "register", "127.0.0.1")
        assert error.value.code == "sms_unavailable"
    with database.transaction() as connection:
        assert connection.execute("SELECT consumed FROM otp_challenges").fetchone()[0] == (
            reply != "accepted"
        )
