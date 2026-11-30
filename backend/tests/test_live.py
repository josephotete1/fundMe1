import smtplib
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from fundme import hosting, live
from fundme.api import create_app
from fundme.config import Settings


# Supply example credentials accepted by configuration validation without contacting a provider.
def live_values():
    return {
        "FUNDME_DATABASE_OWNER_URL": "postgresql://owner:private-owner@ep-fixture.aws.neon.tech/neondb?sslmode=verify-full",
        "FUNDME_PUBLIC_API_URL": "https://fundme.example.com",
        "FUNDME_RESEND_API_KEY": "private-email-key",
        "FUNDME_EMAIL_FROM": "fundMe <verify@example.com>",
        "FUNDME_FLUTTERWAVE_SECRET_KEY": "FLWSECK-live-fixture",
        "FUNDME_FLUTTERWAVE_ACCOUNT_ID": "12345",
        "FUNDME_AUTH_SECRET": "private-authentication-secret-" * 2,
        "FUNDME_METRICS_TOKEN": "private-metrics-secret-" * 2,
        "FUNDME_FLUTTERWAVE_WEBHOOK_SECRET": "private-webhook-secret-" * 2,
        "FUNDME_RUNTIME_DB_PASSWORD": "private-runtime-password-" * 2,
    }


def test_private_file_is_parsed_without_executing_shell(tmp_path):
    path = tmp_path / ".env"
    marker = tmp_path / "must-not-exist"
    path.write_text(
        f"# ignored\nexport SECRET='$(touch {marker})'\n"
        'SENDER="fundMe <verify@example.com>" # comment\nEMPTY=\n'
    )
    assert live.read_environment(path) == {
        "SECRET": f"$(touch {marker})",
        "SENDER": "fundMe <verify@example.com>",
        "EMPTY": "",
    }
    assert not marker.exists()
    path.write_text("SECRET='private-unclosed-value")
    with pytest.raises(ValueError, match="Check the quoting for SECRET") as error:
        live.read_environment(path)
    assert "private-unclosed-value" not in str(error.value)


def test_live_preparation_requires_real_providers_and_removes_owner(tmp_path):
    values, runtime = live.prepare(tmp_path / ".env", live_values())
    settings = Settings.from_environment(runtime)
    assert settings.environment == "production" and settings.provider_mode == "live"
    assert settings.payment_provider == "flutterwave" and settings.email_provider == "resend"
    assert not settings.demo_enabled and not settings.test_otp
    assert "FUNDME_DATABASE_OWNER_URL" not in runtime
    assert "private-owner" not in str(runtime)
    assert "fundme_runtime:" in settings.database_url
    # Ordinary environment startup defaults to production even without a flag.
    runtime.pop("FUNDME_ENVIRONMENT")
    runtime.pop("FUNDME_PROVIDER_MODE")
    assert Settings.from_environment(runtime).environment == "production"
    assert values["FUNDME_DATABASE_OWNER_URL"]


@pytest.mark.parametrize(
    "override",
    [
        {"FUNDME_ENVIRONMENT": "test"},
        {"FUNDME_PROVIDER_MODE": "test"},
        {"FUNDME_DEMO_ENABLED": "true"},
        {"FUNDME_TEST_OTP": "246810"},
        {"FUNDME_EMAIL_PROVIDER": ""},
        {"FUNDME_PAYMENT_PROVIDER": ""},
    ],
)
def test_live_launcher_has_no_simulated_fallback(tmp_path, override):
    with pytest.raises(ValueError, match="Live startup requires"):
        live.prepare(tmp_path / ".env", {**live_values(), **override})


def test_missing_live_settings_report_names_without_secrets(tmp_path):
    values = live_values()
    del values["FUNDME_RESEND_API_KEY"]
    with pytest.raises(ValueError, match="FUNDME_RESEND_API_KEY") as error:
        live.prepare(tmp_path / ".env", values)
    assert all(secret not in str(error.value) for secret in values.values())
    with pytest.raises(ValueError, match="Production requires PostgreSQL"):
        Settings.from_environment({})
    with pytest.raises(ValueError, match="restricted to automated tests"):
        Settings(demo_enabled=True)


def test_live_launcher_accepts_smtp_without_a_resend_key(tmp_path):
    values = {
        **live_values(),
        "FUNDME_EMAIL_PROVIDER": "smtp",
        "FUNDME_RESEND_API_KEY": "",
        "FUNDME_SMTP_HOST": "smtp.example.com",
        "FUNDME_SMTP_USERNAME": "verify@example.com",
        "FUNDME_SMTP_PASSWORD": "private-test-mail-password",
    }
    _, runtime = live.prepare(tmp_path / ".env", values)
    settings = Settings.from_environment(runtime)
    assert settings.email_provider == "smtp" and settings.smtp_port == 465
    with pytest.raises(ValueError, match="FUNDME_SMTP_PASSWORD"):
        live.prepare(tmp_path / ".env", {**values, "FUNDME_SMTP_PASSWORD": ""})


# Compare the file before and after a refused or accepted login, including its access
# permissions.
@pytest.mark.parametrize("accepted", [True, False])
def test_gmail_setup_only_persists_accepted_credentials(tmp_path, monkeypatch, capsys, accepted):
    path = tmp_path / ".env"
    original = (
        "# Preserve unrelated settings\nFUNDME_EMAIL_PROVIDER=smtp\n"
        "FUNDME_SMTP_HOST=smtp.gmail.com\nFUNDME_SMTP_USERNAME=user@gmail.com\n"
        "FUNDME_SMTP_PASSWORD=previous\nOTHER=keep\n"
    )
    path.write_text(original)
    monkeypatch.setattr(live.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(live.getpass, "getpass", lambda _: "abcd efgh ijkl mnop")
    login = MagicMock()
    monkeypatch.setattr(live, "authenticated_smtp", login)
    if accepted:
        live.set_gmail_password(path)
        assert live.read_environment(path)["FUNDME_SMTP_PASSWORD"] == "abcdefghijklmnop"
        assert path.read_text() == original.replace("previous", "abcdefghijklmnop")
        assert path.stat().st_mode & 0o777 == 0o600
    else:
        login.side_effect = smtplib.SMTPAuthenticationError(535, b"invalid")
        with pytest.raises(SystemExit, match="Gmail rejected"):
            live.set_gmail_password(path)
        assert path.read_text() == original
    login.assert_called_once_with("smtp.gmail.com", 465, "user@gmail.com", "abcdefghijklmnop")
    output = capsys.readouterr()
    assert "abcdefghijklmnop" not in output.out + output.err


def test_installed_api_never_exposes_simulator_or_creates_sample_wallet(tmp_path):
    settings = Settings(
        environment="test", demo_enabled=True, database_path=tmp_path / "isolated.sqlite3"
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/database").status_code == 200
        assert client.get("/v1/demo/config").status_code == 404
        paths = client.get("/openapi.json").json()["paths"]
        assert not any("simulate" in path or "_fixtures" in path for path in paths)
        with client.app.state.wallet_service.database.transaction() as connection:
            assert connection.execute("SELECT COUNT(*) FROM wallets").fetchone()[0] == 0


@pytest.mark.parametrize(
    "host,mode,plain",
    [
        ("ep-fixture.aws.neon.tech", "verify-full", True),
        ("postgres.example.com", "verify-full", False),
        ("neon.tech.example.com", "verify-full", False),
    ],
)
def test_neon_roles_receive_password_over_verified_tls(host, mode, plain):
    database = MagicMock(url=f"postgresql://owner:fixture@{host}/fundme?sslmode={mode}")
    raw = database.transaction.return_value.__enter__.return_value.raw
    raw.execute.return_value.fetchone.side_effect = [{"owner": "owner", "database": "fundme"}, None]
    raw.pgconn.encrypt_password.return_value = b"SCRAM-fixture-verifier"
    password = "private-runtime-password-" * 2
    hosting.provision_runtime(database, "fundme_runtime", password)
    statement = raw.execute.call_args_list[2].args[0].as_string()
    assert (password in statement) is plain
    assert ("SCRAM-fixture-verifier" in statement) is not plain


def test_neon_role_provisioning_refuses_unverified_tls():
    database = MagicMock(
        url="postgresql://owner:fixture@ep-fixture.aws.neon.tech/fundme?sslmode=require"
    )
    raw = database.transaction.return_value.__enter__.return_value.raw
    raw.execute.return_value.fetchone.side_effect = [{"owner": "owner", "database": "fundme"}, None]
    with pytest.raises(ValueError, match="verified TLS"):
        hosting.provision_runtime(database, "fundme_runtime", "private-runtime-password-" * 2)
    assert raw.execute.call_count == 2
