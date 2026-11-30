from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from fundme.auth import AuthService, Principal
from fundme.config import Settings
from fundme.database import Connection
from fundme.domain import (
    DEMO_MAX_AMOUNT_MINOR,
    DEMO_MAX_RECIPIENTS,
    DEMO_MIN_AMOUNT_MINOR,
    DomainError,
    Network,
)
from fundme.funding import funding_restriction
from fundme.schemas import BatchInput
from fundme.service import WalletService

router = APIRouter(prefix="/v1", tags=["Accounts and wallets"])


# All account request bodies inherit these rules. Unexpected fields are rejected before the
# handler runs.
class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CodeInput(Input):
    phone_number: str = Field(default="", max_length=30)
    email: str = Field(default="", max_length=254)
    purpose: Literal["register", "signin", "recover"]
    locale: Literal["en-NG", "fr-NG"] = "en-NG"


class VerifyInput(Input):
    challenge_id: str = Field(min_length=1, max_length=64)
    code: str = Field(pattern=r"^[0-9]{6}$")
    pin: str = Field(pattern=r"^[0-9]{6}$")
    name: str = Field(default="", max_length=80)
    device_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,128}$")
    device_name: str = Field(default="My device", min_length=1, max_length=80)
    replace_device: bool = False
    remember_device: bool = True
    recovery_code: str = Field(default="", max_length=128)
    rotate_recovery_code: bool = False


class PinInput(Input):
    pin: str = Field(pattern=r"^[0-9]{6}$")


class ConfirmationInput(BatchInput):
    pin: str = Field(pattern=r"^[0-9]{6}$")
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_-]{16,128}$")


class PreferencesInput(Input):
    low_balance_threshold_minor: int = Field(strict=True, ge=0, le=100_000_000)
    notifications_enabled: bool


def auth_service(request: Request) -> AuthService:
    request.app.state.ensure_database()
    return request.app.state.auth_service


# Resolve the session token to the signed-in account and device before reading any wallet data.
def principal(request: Request, auth: Annotated[AuthService, Depends(auth_service)]) -> Principal:
    header = request.headers.get("Authorization", "")
    if header and not header.startswith("Bearer "):
        raise DomainError("authentication_required", "Sign in to continue.", 401)
    token = (
        header[7:] if header.startswith("Bearer ") else request.cookies.get("fundme_session", "")
    )
    if not header and token and request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("Origin", "")
        if origin not in request.app.state.settings.allowed_origins:
            raise DomainError("invalid_origin", "This request origin is not permitted.", 403)
    user = auth.authenticate(token)
    auth._rate_limit(f"api:{user.account_id}", 300, 60)
    return user


Auth = Annotated[AuthService, Depends(auth_service)]
User = Annotated[Principal, Depends(principal)]


def wallet_service(request: Request) -> WalletService:
    request.app.state.ensure_database()
    return request.app.state.wallet_service


Wallets = Annotated[WalletService, Depends(wallet_service)]


@router.post("/auth/request-code")
def request_code(body: CodeInput, request: Request, auth: Auth) -> dict:
    return auth.request_code(
        body.phone_number,
        body.purpose,
        request.client.host if request.client else "unknown",
        email=body.email,
        locale=body.locale,
    )


@router.get("/auth/options")
def auth_options(request: Request) -> dict:
    settings = request.app.state.settings
    local = settings.demo_enabled or bool(settings.test_otp)
    channels = []
    if settings.email_provider or local:
        channels.append("email")
    if settings.termii_api_key or local:
        channels.append("sms")
    return {"channels": channels, "default_channel": channels[0] if channels else "email"}


@router.post("/auth/verify-code")
def verify_code(body: VerifyInput, response: Response, request: Request, auth: Auth) -> dict:
    origin = request.headers.get("Origin")
    if origin is not None and origin not in request.app.state.settings.allowed_origins:
        raise DomainError("invalid_origin", "This request origin is not permitted.", 403)
    result = auth.finish(**body.model_dump())
    response.set_cookie(
        "fundme_session",
        result["token"],
        httponly=True,
        samesite="strict",
        secure=request.app.state.settings.environment == "production"
        or request.url.scheme == "https",
        max_age=7 * 86400 if body.remember_device else None,
        path="/v1",
    )
    return result


@router.get("/auth/me")
def me(user: User, auth: Auth) -> dict:
    return auth.profile(user)


@router.post("/auth/unlock")
def unlock(body: PinInput, user: User, auth: Auth) -> dict:
    auth.verify_pin(user, body.pin)
    return auth.profile(user)


@router.post("/auth/logout")
def logout(response: Response, user: User, auth: Auth) -> dict:
    auth.logout(user)
    response.delete_cookie("fundme_session", path="/v1")
    return {"signed_out": True}


@router.get("/auth/devices")
def devices(user: User, auth: Auth) -> list[dict]:
    return auth.devices(user)


@router.post("/auth/devices/{device_id}/revoke")
def revoke(device_id: str, body: PinInput, user: User, auth: Auth, response: Response) -> dict:
    auth.revoke(user, device_id, body.pin)
    if device_id == user.device_id:
        response.delete_cookie("fundme_session", path="/v1")
    return {"revoked": True}


@router.post("/auth/confirm-batch")
def confirm(body: ConfirmationInput, user: User, auth: Auth) -> dict:
    proof = auth.confirm_batch(
        user, body.pin, body.idempotency_key, [item.to_domain() for item in body.recipients]
    )
    return {"confirmation_token": proof, "expires_in": 120}


def available_networks(settings: Settings, wallet_mode: str) -> list[str]:
    if wallet_mode == "local" and settings.demo_enabled:
        return list(Network)
    if settings.airtime_provider and wallet_mode == settings.provider_mode:
        return list(settings.flutterwave_airtime_billers)
    return []


# The client uses these settings to decide which actions this wallet can perform.
@router.get("/config")
def config(user: User, request: Request, wallets: Wallets) -> dict:
    settings = request.app.state.settings
    with wallets.database.transaction() as connection:
        wallet = wallets._wallet(connection, user.account_id)
        restriction = funding_restriction(connection, settings, wallet["provider_mode"])
    networks = available_networks(settings, wallet["provider_mode"])
    return {
        "is_demo": wallet["is_demo"],
        "currency": "NGN",
        "min_amount_minor": DEMO_MIN_AMOUNT_MINOR,
        "max_amount_minor": DEMO_MAX_AMOUNT_MINOR,
        "max_recipients": DEMO_MAX_RECIPIENTS,
        "authentication_required": True,
        "funding_available": restriction is None,
        "funding_unavailable_reason": restriction.code if restriction else None,
        "airtime_available": bool(networks),
        "available_networks": networks,
        "push_available": settings.push_enabled,
        "support_email": settings.support_email or None,
    }


@router.get("/wallet")
def wallet(user: User, wallets: Wallets) -> dict:
    return wallets.wallet(user.account_id)


@router.get("/history")
def history(
    user: User,
    wallets: Wallets,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=36)] = None,
    query: Annotated[str, Query(max_length=160)] = "",
    status: Literal["all", "pending", "successful", "failed"] = "all",
    network: Literal["all", "MTN", "AIRTEL", "GLO", "9MOBILE"] = "all",
) -> dict:
    return wallets.history(
        user.account_id, limit=limit, cursor=cursor, query=query, status=status, network=network
    )


@router.get("/activity")
def activity(
    user: User,
    wallets: Wallets,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=50)] = None,
    query: Annotated[str, Query(max_length=160)] = "",
    kind: Literal["all", "deposits", "recharges"] = "all",
    status: Literal["all", "pending", "successful", "failed"] = "all",
    network: Literal["all", "MTN", "AIRTEL", "GLO", "9MOBILE"] = "all",
) -> dict:
    from fundme.timeline import timeline

    return timeline(
        wallets,
        user.account_id,
        kind=kind,
        query=query,
        status=status,
        network=network,
        limit=limit,
        cursor=cursor,
    )


@router.get("/preferences")
def preferences(user: User, wallets: Wallets) -> dict:
    return wallets.preferences(user.account_id)


@router.post("/preferences")
def save_preferences(body: PreferencesInput, user: User, wallets: Wallets) -> dict:
    return wallets.set_preferences(
        user.account_id, body.low_balance_threshold_minor, body.notifications_enabled
    )


@router.get("/notifications")
def notifications(
    user: User,
    wallets: Wallets,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=36)] = None,
) -> dict:
    return wallets.notifications(user.account_id, limit=limit, cursor=cursor)


@router.post("/notifications/read")
def read_notifications(user: User, wallets: Wallets) -> dict:
    wallets.read_notifications(user.account_id)
    return {"read": True}


@router.get("/batches")
def batches(
    user: User, wallets: Wallets, limit: Annotated[int, Query(ge=1, le=50)] = 50
) -> list[dict]:
    return wallets.batches(user.account_id, limit)


@router.get("/batches/lookup")
def lookup(
    user: User,
    wallets: Wallets,
    idempotency_key: Annotated[str, Query(min_length=16, max_length=128)],
) -> dict:
    return wallets.find_batch_by_key(user.account_id, idempotency_key)


@router.post("/batches")
def create(
    body: BatchInput,
    response: Response,
    user: User,
    auth: Auth,
    wallets: Wallets,
    request: Request,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    confirmation: Annotated[str, Header(alias="X-Confirmation")] = "",
) -> dict:
    recipients = [item.to_domain() for item in body.recipients]

    # Redeem the approval inside the same transaction that reserves the batch total.
    def authorize_new(connection: Connection) -> None:
        # create_batch has already checked for a committed replay under the writer lock.
        mode = connection.execute(
            "SELECT provider_mode FROM wallets WHERE id=?", (user.account_id,)
        ).fetchone()[0]
        networks = available_networks(request.app.state.settings, mode)
        if not networks:
            raise DomainError(
                "airtime_unavailable", "Airtime purchases are not yet available.", 503
            )
        if any(item.network not in networks for item in recipients):
            raise DomainError(
                "airtime_network_unavailable", "This network is temporarily unavailable.", 503
            )
        auth.consume_confirmation(connection, user, confirmation, idempotency_key, recipients)

    batch, created = wallets.create_batch(
        user.account_id, idempotency_key, recipients, authorize=authorize_new
    )
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/v1/batches/{batch['id']}"
    return batch


@router.get("/batches/{batch_id}")
def batch(batch_id: str, user: User, wallets: Wallets) -> dict:
    return wallets.batch(user.account_id, batch_id)


@router.get("/recent-numbers")
def recent(user: User, wallets: Wallets) -> list[dict]:
    return wallets.recent_numbers(user.account_id)


@router.get("/recharges/{recharge_id}/receipt")
def receipt(recharge_id: str, user: User, wallets: Wallets) -> dict:
    return wallets.receipt(user.account_id, recharge_id)
