import hmac
import re
from contextlib import asynccontextmanager
from threading import Lock
from time import perf_counter
from uuid import uuid4

from anyio import to_thread
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

from fundme.account_api import router as account_router
from fundme.auth import AuthService
from fundme.config import Settings
from fundme.database import Database
from fundme.domain import DomainError
from fundme.funding import FundingService
from fundme.jobs import financial_worker_ready
from fundme.production_api import router as production_router
from fundme.providers import Flutterwave
from fundme.service import WalletService


# Build the API with routes, shared services and request handling for this installation.
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_environment()
    registry = CollectorRegistry()
    request_count = Counter(
        "fundme_http_requests_total",
        "API responses",
        ["method", "route", "status"],
        registry=registry,
    )
    latency = Histogram(
        "fundme_http_request_seconds", "API request latency", ["method", "route"], registry=registry
    )
    job_counts = Gauge(
        "fundme_jobs", "Durable jobs by state", ["kind", "status"], registry=registry
    )
    worker_age = Gauge(
        "fundme_worker_heartbeat_age_seconds", "Time since last worker heartbeat", registry=registry
    )
    pending_age = Gauge(
        "fundme_oldest_pending_seconds", "Age of oldest pending recharge", registry=registry
    )
    review_count = Gauge(
        "fundme_reconciliation_alerts", "Unresolved reconciliation alerts", registry=registry
    )

    # Open shared resources at startup and release them when the API shuts down.
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Bound simultaneous Argon2 operations on small hosting instances.
        limiter = to_thread.current_default_thread_limiter()
        previous_limit = limiter.total_tokens
        limiter.total_tokens = settings.max_sync_requests
        database = Database.from_settings(settings)
        service = WalletService(
            database,
            airtime_provider=settings.airtime_provider,
            provider_mode=settings.provider_mode,
        )
        provider = Flutterwave(settings)
        initialized = False
        lock = Lock()

        def ensure_database():
            nonlocal initialized
            with lock:
                if not initialized:
                    if settings.environment == "production":
                        database.check_schema()
                    else:
                        database.initialize()
                    initialized = True

        app.state.ensure_database = ensure_database
        app.state.settings = settings
        app.state.wallet_service = service
        app.state.auth_service = AuthService(database, settings)
        app.state.funding_service = FundingService(database, provider)
        try:
            yield
        finally:
            provider.close()
            limiter.total_tokens = previous_limit

    app = FastAPI(
        title="fundMe API",
        version="0.3.0",
        description="Account and wallet API. Test-wallet routes never issue real airtime.",
        lifespan=lifespan,
        docs_url=None if settings.environment == "production" else "/docs",
        redoc_url=None if settings.environment == "production" else "/redoc",
        openapi_url=None if settings.environment == "production" else "/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_methods=["GET", "POST"],
        allow_headers=[
            "Content-Type",
            "Idempotency-Key",
            "X-Request-ID",
            "Authorization",
            "X-Confirmation",
        ],
        expose_headers=["X-Request-ID", "Location"],
        allow_credentials=True,
    )

    # Assign a tracking ID to the request and measure the time spent handling its route.
    @app.middleware("http")
    async def request_metadata(request: Request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request.state.request_id = (
            incoming if re.fullmatch(r"[A-Za-z0-9_-]{8,64}", incoming) else str(uuid4())
        )
        started = perf_counter()
        response = None
        try:
            response = await call_next(request)
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            status = str(response.status_code if response is not None else 500)
            request_count.labels(request.method, route, status).inc()
            latency.labels(request.method, route).observe(perf_counter() - started)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable"
            if settings.web_directory
            and response.status_code in {200, 304}
            and request.url.path.startswith(("/assets/", "/_expo/static/"))
            else "no-store"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if settings.environment == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    # Translate a business rule into the HTTP status and stable error code the app expects.
    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {"code": exc.code, "message": exc.message, "details": exc.details},
                "request_id": request.state.request_id,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_request",
                    "message": "Check the request fields and try again.",
                    "details": {
                        "fields": [
                            {"path": list(error["loc"]), "message": error["msg"]}
                            for error in exc.errors()
                        ]
                    },
                },
                "request_id": request.state.request_id,
            },
        )

    @app.get("/health", tags=["Health"])
    def health() -> dict:
        return {
            "status": "ok",
            "service": "fundMe",
            "mode": "test" if settings.demo_enabled else settings.environment,
        }

    @app.get("/health/ready", tags=["Health"])
    def ready(request: Request) -> dict:
        request.app.state.ensure_database()
        with request.app.state.wallet_service.database.transaction() as connection:
            connection.execute("SELECT COUNT(*) FROM wallet_preferences").fetchone()
            flag = connection.execute(
                "SELECT 1 FROM operational_flags WHERE value='required'"
            ).fetchone()
            if flag:
                raise DomainError(
                    "reconciliation_required", "Financial processing needs review.", 503
                )
            if (
                settings.payment_provider or settings.airtime_provider or settings.push_enabled
            ) and not financial_worker_ready(connection):
                raise DomainError("worker_unavailable", "Payment processing is not ready.", 503)
        return {"status": "ready"}

    @app.get("/health/database", tags=["Health"])
    def database_health(request: Request) -> dict:
        # An orchestrator must not restart a healthy API because financial work
        # is intentionally paused for restore review or a worker is restarting.
        request.app.state.ensure_database()
        with request.app.state.wallet_service.database.transaction() as connection:
            connection.execute("SELECT COUNT(*) FROM wallet_preferences").fetchone()
        return {"status": "ready"}

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request) -> Response:
        if not settings.metrics_token:
            raise DomainError("not_found", "Not found.", 404)
        provided = request.headers.get("Authorization", "")
        if not hmac.compare_digest(provided, f"Bearer {settings.metrics_token}"):
            raise DomainError("authentication_required", "Metrics authorization is required.", 401)
        import time
        from datetime import datetime

        request.app.state.ensure_database()
        with request.app.state.wallet_service.database.transaction() as connection:
            job_counts.clear()
            for row in connection.execute(
                "SELECT kind, status, COUNT(*) AS total FROM jobs GROUP BY kind, status"
            ):
                job_counts.labels(row["kind"], row["status"]).set(row["total"])
            worker = connection.execute(
                "SELECT seen_at FROM worker_heartbeats WHERE name='financial'"
            ).fetchone()
            worker_age.set(time.time() - worker[0] if worker else 1_000_000)
            pending = connection.execute(
                "SELECT MIN(created_at) FROM recharges WHERE status='pending'"
            ).fetchone()[0]
            pending_age.set(
                max(0, time.time() - datetime.fromisoformat(pending).timestamp()) if pending else 0
            )
            review_count.set(
                connection.execute(
                    "SELECT COUNT(*) FROM reconciliation_alerts WHERE resolved_at IS NULL"
                ).fetchone()[0]
            )
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    app.include_router(account_router)
    app.include_router(production_router)
    if settings.web_directory:
        from fundme.web import mount_web

        mount_web(app, settings.web_directory)
    return app
