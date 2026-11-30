from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fundme.api import create_app
from fundme.config import Settings


# Build one valid test request. Individual cases alter a field to exercise the corresponding API
# rule.
def payload(amount=10_000):
    return {
        "recipients": [
            {
                "phone_number": "08012345678",
                "name": "Ada",
                "network": "MTN",
                "amount_minor": amount,
            }
        ]
    }


def test_demo_is_explicitly_opt_in_and_production_is_refused(tmp_path):
    with TestClient(create_app(Settings(database_path=tmp_path / "unused.sqlite3"))) as client:
        assert client.get("/health").json()["mode"] == "development"
        assert client.get("/v1/demo/wallet").status_code == 404
    assert not (tmp_path / "unused.sqlite3").exists()
    with pytest.raises(ValueError, match="Production cannot"):
        Settings(environment="production", demo_enabled=True)


def test_complete_api_flow_and_recovery(client):
    headers = {"Idempotency-Key": str(uuid4()), "X-Request-ID": "test-request-123"}
    response = client.post("/v1/demo/batches", json=payload(), headers=headers)
    assert response.status_code == 201
    assert response.headers["X-Request-ID"] == "test-request-123"
    assert response.headers["Cache-Control"] == "no-store"
    batch = response.json()
    assert client.get(response.headers["Location"]).json() == batch
    replay = client.post("/v1/demo/batches", json=payload(), headers=headers)
    assert replay.status_code == 200
    assert replay.json()["id"] == batch["id"]
    recovered = client.get(
        "/v1/demo/batches/lookup", params={"idempotency_key": headers["Idempotency-Key"]}
    )
    assert recovered.json() == batch
    receipt_path = f"/v1/demo/recharges/{batch['items'][0]['id']}/receipt"
    assert client.get(receipt_path).status_code == 409
    response = client.post(
        f"/v1/demo/batches/{batch['id']}/simulate", json={"scenario": "successful"}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "successful"
    assert client.get(receipt_path).json()["is_demo"]
    assert client.get("/v1/demo/wallet").json()["available_minor"] == 990_000
    assert client.get("/v1/demo/recent-numbers").json() == [
        {"phone_number": "+2348012345678", "name": "Ada", "network": "MTN"}
    ]
    assert len(client.get("/v1/demo/batches").json()) == 1


@pytest.mark.parametrize("amount", [True, 100.5, "10000", -1, 0, 1])
def test_api_rejects_coerced_or_invalid_money(client, amount):
    response = client.post(
        "/v1/demo/batches", json=payload(amount), headers={"Idempotency-Key": str(uuid4())}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["request_id"] == response.headers["X-Request-ID"]


def test_idempotency_key_and_unknown_fields_are_validated(client):
    assert client.post("/v1/demo/batches", json=payload()).status_code == 422
    body = payload()
    body["client_verified"] = True
    assert (
        client.post(
            "/v1/demo/batches", json=body, headers={"Idempotency-Key": str(uuid4())}
        ).status_code
        == 422
    )


def test_insufficient_funds_error_exposes_actionable_shortfall(client):
    response = client.post(
        "/v1/demo/batches", json=payload(1_100_000), headers={"Idempotency-Key": str(uuid4())}
    )
    assert response.status_code == 409
    assert response.json()["error"]["details"] == {
        "total_minor": 1_100_000,
        "available_minor": 1_000_000,
        "shortfall_minor": 100_000,
    }


def test_production_style_client_callbacks_cannot_credit_or_finalize(client):
    assert client.post("/v1/deposits", json={"success": True}).status_code == 404
    assert client.post("/v1/webhooks/payment", json={"success": True}).status_code == 404
