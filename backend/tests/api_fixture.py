"""HTTP fixtures for automated tests; never included in the installed package."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fixture_schemas import BatchResponse, ReceiptResponse, RecentRecipientResponse, WalletResponse
from simulator import SimulationInput, simulate_batch

from fundme.account_api import User, Wallets
from fundme.api import create_app as application
from fundme.config import Settings
from fundme.database import Database
from fundme.domain import (
    DEMO_MAX_AMOUNT_MINOR,
    DEMO_MAX_RECIPIENTS,
    DEMO_MIN_AMOUNT_MINOR,
    DEMO_WALLET_ID,
)
from fundme.schemas import BatchInput
from fundme.service import WalletService


def get_service(request: Request) -> WalletService:
    return request.app.state.wallet_service


Service = Annotated[WalletService, Depends(get_service)]
demo = APIRouter(prefix="/v1/demo", tags=["Local simulator — sample funds only"])


@demo.get("/config")
def demo_config() -> dict:
    return {
        "is_demo": True,
        "currency": "NGN",
        "min_amount_minor": DEMO_MIN_AMOUNT_MINOR,
        "max_amount_minor": DEMO_MAX_AMOUNT_MINOR,
        "max_recipients": DEMO_MAX_RECIPIENTS,
    }


@demo.get("/wallet", response_model=WalletResponse)
def wallet(service: Service) -> dict:
    return service.wallet(DEMO_WALLET_ID)


@demo.get("/batches", response_model=list[BatchResponse])
def batches(service: Service, limit: Annotated[int, Query(ge=1, le=50)] = 50) -> list[dict]:
    return service.batches(DEMO_WALLET_ID, limit)


@demo.get("/batches/lookup", response_model=BatchResponse)
def lookup_batch(
    service: Service,
    idempotency_key: Annotated[str, Query(min_length=16, max_length=128)],
) -> dict:
    """Recover an uncertain submission by reading; never submit on app reopening."""
    return service.find_batch_by_key(DEMO_WALLET_ID, idempotency_key)


@demo.post("/batches", response_model=BatchResponse, status_code=201)
def create_batch(
    body: BatchInput,
    response: Response,
    service: Service,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
) -> dict:
    batch, created = service.create_batch(
        DEMO_WALLET_ID, idempotency_key, [recipient.to_domain() for recipient in body.recipients]
    )
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/v1/demo/batches/{batch['id']}"
    return batch


@demo.get("/batches/{batch_id}", response_model=BatchResponse)
def batch(batch_id: str, service: Service) -> dict:
    return service.batch(DEMO_WALLET_ID, batch_id)


@demo.post("/batches/{batch_id}/simulate", response_model=BatchResponse)
def simulate(batch_id: str, body: SimulationInput, service: Service) -> dict:
    return simulate_batch(service, DEMO_WALLET_ID, batch_id, body.scenario)


@demo.get("/recent-numbers", response_model=list[RecentRecipientResponse])
def recent_numbers(service: Service) -> list[dict]:
    return service.recent_numbers(DEMO_WALLET_ID)


@demo.get("/recharges/{recharge_id}/receipt", response_model=ReceiptResponse)
def receipt(recharge_id: str, service: Service) -> dict:
    return service.receipt(DEMO_WALLET_ID, recharge_id)


# Build the normal API first, then mount the test-only endpoints used by browser and device
# tests.
def create_app(settings=None):
    settings = settings or Settings.from_environment()
    if settings.environment != "test":
        raise RuntimeError("HTTP fixtures require the isolated test environment.")
    database = Database.from_settings(settings)
    database.initialize()
    WalletService(database).create_demo_wallet(DEMO_WALLET_ID)
    app = application(settings)
    app.include_router(demo)

    @app.post("/_fixtures/resolve-pending")
    def resolve_native_fixtures():
        with database.transaction() as connection:
            pending = connection.execute(
                "SELECT DISTINCT b.id, b.wallet_id FROM batches b "
                "JOIN recharges r ON r.batch_id=b.id WHERE r.status='pending'"
            ).fetchall()
        for batch in pending:
            simulate_batch(WalletService(database), batch["wallet_id"], batch["id"], "successful")
        return {"resolved": len(pending)}

    @app.post("/v1/batches/{batch_id}/simulate")
    def resolve_fixture(batch_id: str, body: SimulationInput, user: User, wallets: Wallets):
        return simulate_batch(wallets, user.account_id, batch_id, body.scenario)

    return app
