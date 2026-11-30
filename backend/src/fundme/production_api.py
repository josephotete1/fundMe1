"""Funding, device-signature confirmation, and notification endpoints."""

from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import EmailStr, Field

from fundme.account_api import Auth, Input, PinInput, User
from fundme.biometrics import BiometricService
from fundme.domain import DomainError
from fundme.jobs import enqueue
from fundme.push import PushService
from fundme.schemas import BatchInput

router = APIRouter(prefix="/v1", tags=["Payments and device confirmation"])


# Validate the receipt email and integer amount. The wallet identity comes from authentication.
class FundingInput(Input):
    amount_minor: int = Field(strict=True, ge=10_000, le=100_000_000)
    email: EmailStr = Field(max_length=254)


class EnrollInput(PinInput):
    public_key: str = Field(min_length=80, max_length=1000)


class BiometricBatchInput(BatchInput):
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_-]{16,128}$")


class BiometricConfirmInput(BiometricBatchInput):
    challenge_id: str = Field(max_length=64)
    signature: str = Field(max_length=1000)


class PushInput(Input):
    token: str = Field(max_length=250)


# The service returns a payment record and a flag. HTTP 201 identifies a new deposit request.
@router.post("/funding")
def create_funding(
    body: FundingInput,
    user: User,
    auth: Auth,
    request: Request,
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
) -> dict:
    auth._rate_limit(f"funding:{user.account_id}", 10, 600)
    result, created = request.app.state.funding_service.create(
        user.account_id, idempotency_key, body.amount_minor, str(body.email)
    )
    response.status_code = 201 if created else 200
    return result


@router.get("/funding")
def funding_history(
    user: User,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=36)] = None,
) -> dict:
    return request.app.state.funding_service.history(user.account_id, limit, cursor)


# Find the original deposit when the client saved its request key but lost the server response.
@router.get("/funding/lookup")
def lookup_funding(
    user: User,
    auth: Auth,
    request: Request,
    idempotency_key: Annotated[str, Query(min_length=16, max_length=128)],
) -> dict:
    with auth.database.transaction() as connection:
        row = connection.execute(
            "SELECT id FROM funding_intents WHERE wallet_id=? AND idempotency_key=?",
            (user.account_id, idempotency_key),
        ).fetchone()
    if not row:
        raise DomainError("funding_not_found", "Payment not found.", 404)
    return request.app.state.funding_service.get(user.account_id, row["id"])


@router.get("/funding/{identity}")
def funding(identity: str, user: User, request: Request) -> dict:
    return request.app.state.funding_service.get(user.account_id, identity)


# Schedule another provider check for an outstanding payment when the customer requests a
# refresh.
@router.post("/funding/{identity}/refresh")
def refresh_funding(identity: str, user: User, auth: Auth, request: Request) -> dict:
    result = request.app.state.funding_service.get(user.account_id, identity)
    auth._rate_limit(f"funding-refresh:{user.account_id}", 6, 60)
    if result["status"] != "credited":
        with auth.database.transaction(write=True) as connection:
            import time

            enqueue(
                connection,
                "funding_verify",
                identity,
                f"funding-refresh:{identity}:{int(time.time()) // 30}",
            )
    return result


@router.get("/payments/return", include_in_schema=False)
def payment_return(
    request: Request,
    tx_ref: Annotated[str, Query(max_length=100)] = "",
    transaction_id: Annotated[str, Query(pattern=r"^[0-9]{0,24}$")] = "",
):
    settings = request.app.state.settings
    if not settings.payment_provider:
        raise DomainError("not_found", "Not found.", 404)
    request.app.state.ensure_database()
    # Redirect parameters only schedule verification. They never credit funds.
    with request.app.state.wallet_service.database.transaction(write=True) as connection:
        row = connection.execute(
            "SELECT id FROM funding_intents WHERE reference=?", (tx_ref,)
        ).fetchone()
        if row and transaction_id:
            enqueue(
                connection,
                "funding_verify",
                row["id"],
                f"return:{row['id']}:{transaction_id}",
                payload={"transaction_id": transaction_id},
            )
    target = urlsplit(settings.payment_return_url)
    query = urlencode([*parse_qsl(target.query), ("payment_return", "1")])
    return RedirectResponse(urlunsplit(target._replace(query=query)), status_code=303)


# Read the event under a size limit, then authenticate and persist it for the worker.
@router.post("/webhooks/flutterwave", include_in_schema=False)
async def flutterwave_webhook(request: Request) -> dict:
    settings = request.app.state.settings
    if not (settings.payment_provider or settings.airtime_provider):
        raise DomainError("not_found", "Not found.", 404)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 65_536:
            raise DomainError("webhook_too_large", "Webhook is too large.", 413)
    request.app.state.ensure_database()
    # sqlite/psycopg work must not block the async HTTP event loop.
    from starlette.concurrency import run_in_threadpool

    return await run_in_threadpool(
        request.app.state.funding_service.ingest_webhook, bytes(body), request.headers
    )


@router.post("/auth/biometrics/enroll")
def enroll_biometrics(body: EnrollInput, user: User, auth: Auth) -> dict:
    return BiometricService(auth).enroll(user, body.pin, body.public_key)


@router.post("/auth/biometrics/revoke")
def revoke_biometrics(body: PinInput, user: User, auth: Auth) -> dict:
    return BiometricService(auth).revoke(user, body.pin)


@router.post("/auth/biometrics/challenge")
def biometric_challenge(body: BiometricBatchInput, user: User, auth: Auth) -> dict:
    return BiometricService(auth).challenge(
        user, body.idempotency_key, [r.to_domain() for r in body.recipients]
    )


@router.post("/auth/biometrics/confirm")
def biometric_confirm(body: BiometricConfirmInput, user: User, auth: Auth) -> dict:
    return BiometricService(auth).confirm(
        user,
        body.challenge_id,
        body.signature,
        body.idempotency_key,
        [r.to_domain() for r in body.recipients],
    )


@router.post("/push/register")
def register_push(body: PushInput, user: User, auth: Auth) -> dict:
    return PushService(auth.database, auth.settings).register(user, body.token)
