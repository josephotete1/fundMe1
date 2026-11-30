import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from email.utils import parseaddr
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from email_validator import EmailNotValidError, validate_email


# Check the private host and TLS settings before allowing a connection inside Render's network.
def validate_render_database_url(url: str) -> None:
    parsed = urlparse(url)
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or not re.fullmatch(r"dpg-[a-z0-9]+-[a-z0-9]+", parsed.hostname or "")
        or parsed.port not in {None, 5432}
        or not parsed.username
        or not re.fullmatch(r"/[A-Za-z0-9_]{1,63}", parsed.path)
        or parsed.fragment
        or parse_qs(parsed.query, keep_blank_values=True) != {"sslmode": ["require"]}
    ):
        raise ValueError("Render private databases require an internal host and TLS.")


@dataclass(frozen=True)
class Settings:
    environment: str = "development"
    demo_enabled: bool = False
    database_path: Path = Path(__file__).resolve().parents[2] / "data" / "fundme.sqlite3"
    database_url: str = field(default="", repr=False)
    database_network: str = "public"
    web_directory: Path | None = None
    max_sync_requests: int = 8
    allowed_origins: tuple[str, ...] = ("http://localhost:8081", "http://127.0.0.1:8081")
    auth_secret: str = field(default="fundme-local-development-only-secret", repr=False)
    termii_api_key: str = field(default="", repr=False)
    termii_sender: str = "fundMe"
    termii_base_url: str = "https://api.ng.termii.com"
    email_provider: str = ""
    resend_api_key: str = field(default="", repr=False)
    email_from: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_username: str = ""
    smtp_password: str = field(default="", repr=False)
    support_email: str = ""
    test_otp: str = ""
    metrics_token: str = field(default="", repr=False)
    payment_provider: str = ""
    airtime_provider: str = ""
    provider_mode: str = "test"
    flutterwave_secret_key: str = field(default="", repr=False)
    flutterwave_webhook_secret: str = field(default="", repr=False)
    flutterwave_webhook_mode: str = "verif_hash"
    flutterwave_account_id: str = ""
    flutterwave_airtime_billers: dict = field(default_factory=dict)
    public_api_url: str = ""
    payment_return_url: str = ""
    push_enabled: bool = False
    expo_access_token: str = field(default="", repr=False)
    biometrics_enabled: bool = True

    # Validate settings together so incompatible database, provider or delivery modes fail at
    # startup.
    def __post_init__(self) -> None:
        if self.environment not in {"development", "test", "production"}:
            raise ValueError("Unknown application environment.")
        if self.demo_enabled and self.environment == "development":
            raise ValueError(
                "Sample wallets are restricted to automated tests. Use the live setup."
            )
        if self.database_url and not self.database_url.startswith(("postgresql://", "postgres://")):
            raise ValueError("FUNDME_DATABASE_URL must be a PostgreSQL URL.")
        if self.database_network not in {"public", "render_private"}:
            raise ValueError("Unknown database network.")
        if not 1 <= self.max_sync_requests <= 64:
            raise ValueError("Synchronous request concurrency must be between 1 and 64.")
        if self.test_otp and self.environment != "test":
            raise ValueError("Fixed verification codes are only allowed in tests.")
        if self.test_otp and not re.fullmatch(r"[0-9]{6}", self.test_otp):
            raise ValueError("A test verification code must have six digits.")
        if (self.termii_api_key or self.email_provider) and (
            len(self.auth_secret) < 32 or self.auth_secret == Settings.auth_secret
        ):
            raise ValueError(
                "Configure a private authentication secret before enabling verification delivery."
            )
        if not self.termii_base_url.startswith("https://"):
            raise ValueError("The SMS provider requires HTTPS.")
        if self.email_provider not in {"", "resend", "smtp"}:
            raise ValueError("Unsupported verification email provider.")
        if self.support_email:
            try:
                validate_email(self.support_email, check_deliverability=False)
            except EmailNotValidError:
                raise ValueError("Configure a valid payment support email address.") from None
        if self.email_provider:
            if self.email_provider == "resend" and not self.resend_api_key:
                raise ValueError("Email verification requires a Resend sending key.")
            if self.email_provider == "smtp" and not (
                re.fullmatch(r"[A-Za-z0-9.-]+", self.smtp_host)
                and self.smtp_port in {465, 587}
                and self.smtp_username
                and self.smtp_password
            ):
                raise ValueError(
                    "Configure an SMTP host, TLS port (465 or 587), username and password."
                )
            try:
                if any(ord(character) < 32 for character in self.email_from):
                    raise ValueError
                validate_email(parseaddr(self.email_from)[1], check_deliverability=False)
            except (EmailNotValidError, ValueError):
                raise ValueError("Configure a valid verified email sender address.") from None
        if self.payment_provider not in {"", "flutterwave"} or self.airtime_provider not in {
            "",
            "flutterwave",
        }:
            raise ValueError("Unsupported payment or airtime provider.")
        if self.provider_mode not in {"test", "live"}:
            raise ValueError("Provider mode must be test or live.")
        if self.flutterwave_webhook_mode not in {"verif_hash", "hmac_sha256"}:
            raise ValueError("Select the webhook authentication scheme configured at Flutterwave.")
        if self.payment_provider or self.airtime_provider:
            if self.provider_mode == "live" and self.environment != "production":
                raise ValueError("Live provider processing requires production safeguards.")
            if not self.flutterwave_secret_key or len(self.flutterwave_webhook_secret) < 32:
                raise ValueError(
                    "Provider integration requires a key and a private webhook secret."
                )
            is_test_key = "TEST" in self.flutterwave_secret_key
            if (self.provider_mode == "test") != is_test_key:
                raise ValueError("The Flutterwave key does not match the configured provider mode.")
            if not self.public_api_url.startswith("https://"):
                raise ValueError("Provider callbacks require a public HTTPS API URL.")
        if self.payment_provider and not self.payment_return_url.startswith("https://"):
            raise ValueError("Configure a fixed HTTPS payment return URL.")
        if self.airtime_provider:
            if not self.flutterwave_airtime_billers:
                raise ValueError("Configure verified Flutterwave airtime biller/item codes.")
            for network, mapping in self.flutterwave_airtime_billers.items():
                if network not in {"MTN", "AIRTEL", "GLO", "9MOBILE"} or not isinstance(
                    mapping, dict
                ):
                    raise ValueError("Invalid airtime biller mapping.")
                if set(mapping) != {"biller_code", "item_code"} or not all(
                    isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", code)
                    for code in mapping.values()
                ):
                    raise ValueError("Airtime mappings need biller_code and item_code.")
        if self.environment == "production":
            if self.demo_enabled or self.test_otp or self.provider_mode != "live":
                raise ValueError(
                    "Production cannot enable simulated funds, fixed OTPs, or test providers."
                )
            if not self.database_url:
                raise ValueError("Production requires PostgreSQL.")
            parsed = urlparse(self.database_url)
            sslmode = parse_qs(parsed.query).get("sslmode")
            if self.database_network == "render_private":
                validate_render_database_url(self.database_url)
            elif parsed.hostname not in {"localhost", "127.0.0.1", "::1"} and sslmode != [
                "verify-full"
            ]:
                raise ValueError("Remote PostgreSQL requires sslmode=verify-full.")
            if len(self.auth_secret) < 32 or self.auth_secret == Settings.auth_secret:
                raise ValueError("Production requires a private authentication secret.")
            if not (self.termii_api_key or self.email_provider) or len(self.metrics_token) < 32:
                raise ValueError(
                    "Production requires verification delivery and protected monitoring."
                )
            if not self.allowed_origins or any(
                not origin.startswith("https://") for origin in self.allowed_origins
            ):
                raise ValueError("Production browser origins must use HTTPS.")
            if self.payment_provider and not self.flutterwave_account_id:
                raise ValueError(
                    "Configure the Flutterwave merchant account ID for live verification."
                )
            if self.push_enabled and not self.expo_access_token:
                raise ValueError("Production push delivery requires an Expo access token.")

    # Convert environment strings into the flags, limits and provider options used by both
    # processes.
    @classmethod
    def from_environment(cls, environment: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environment is None else environment
        demo_value = env.get("FUNDME_DEMO_ENABLED", "false").lower()
        if demo_value not in {"true", "false"}:
            raise ValueError("FUNDME_DEMO_ENABLED must be true or false.")
        return cls(
            environment=env.get("FUNDME_ENVIRONMENT", "production"),
            demo_enabled=demo_value == "true",
            database_path=Path(env.get("FUNDME_DATABASE_PATH", str(cls.database_path))),
            database_url=env.get("FUNDME_DATABASE_URL", ""),
            database_network=env.get("FUNDME_DATABASE_NETWORK", "public"),
            web_directory=Path(env["FUNDME_WEB_DIRECTORY"])
            if env.get("FUNDME_WEB_DIRECTORY")
            else None,
            max_sync_requests=int(env.get("FUNDME_MAX_SYNC_REQUESTS", "8")),
            allowed_origins=tuple(
                origin.strip()
                for origin in env.get(
                    "FUNDME_ALLOWED_ORIGINS", ",".join(cls.allowed_origins)
                ).split(",")
                if origin.strip()
            ),
            auth_secret=env.get("FUNDME_AUTH_SECRET", cls.auth_secret),
            termii_api_key=env.get("FUNDME_TERMII_API_KEY", ""),
            termii_sender=env.get("FUNDME_TERMII_SENDER", "fundMe"),
            termii_base_url=env.get("FUNDME_TERMII_BASE_URL", cls.termii_base_url),
            email_provider=env.get("FUNDME_EMAIL_PROVIDER", ""),
            resend_api_key=env.get("FUNDME_RESEND_API_KEY", ""),
            email_from=env.get("FUNDME_EMAIL_FROM", ""),
            smtp_host=env.get("FUNDME_SMTP_HOST", ""),
            smtp_port=int(env.get("FUNDME_SMTP_PORT", "465")),
            smtp_username=env.get("FUNDME_SMTP_USERNAME", ""),
            smtp_password=env.get("FUNDME_SMTP_PASSWORD", ""),
            support_email=env.get("FUNDME_SUPPORT_EMAIL", "").strip(),
            test_otp=env.get("FUNDME_TEST_OTP", ""),
            metrics_token=env.get("FUNDME_METRICS_TOKEN", ""),
            payment_provider=env.get("FUNDME_PAYMENT_PROVIDER", ""),
            airtime_provider=env.get("FUNDME_AIRTIME_PROVIDER", ""),
            provider_mode=env.get(
                "FUNDME_PROVIDER_MODE",
                "live" if env.get("FUNDME_ENVIRONMENT", "production") == "production" else "test",
            ),
            flutterwave_secret_key=env.get("FUNDME_FLUTTERWAVE_SECRET_KEY", ""),
            flutterwave_webhook_secret=env.get("FUNDME_FLUTTERWAVE_WEBHOOK_SECRET", ""),
            flutterwave_webhook_mode=env.get("FUNDME_FLUTTERWAVE_WEBHOOK_MODE", "verif_hash"),
            flutterwave_account_id=env.get("FUNDME_FLUTTERWAVE_ACCOUNT_ID", ""),
            flutterwave_airtime_billers=json.loads(
                env.get("FUNDME_FLUTTERWAVE_AIRTIME_BILLERS", "{}")
            ),
            public_api_url=env.get("FUNDME_PUBLIC_API_URL", "").rstrip("/"),
            payment_return_url=env.get("FUNDME_PAYMENT_RETURN_URL", ""),
            push_enabled=env.get("FUNDME_PUSH_ENABLED", "false").lower() == "true",
            expo_access_token=env.get("FUNDME_EXPO_ACCESS_TOKEN", ""),
            biometrics_enabled=env.get("FUNDME_BIOMETRICS_ENABLED", "true").lower() == "true",
        )
