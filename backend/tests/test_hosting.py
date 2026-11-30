import os
import socket
import subprocess
import sys
import time
from dataclasses import replace
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from financial_support import fund, recipient, register
from psycopg import sql

from fundme import hosting
from fundme.api import create_app
from fundme.config import Settings
from fundme.database import Database
from fundme.operations import mark_restored, verify_store
from fundme.service import WalletService
from fundme.web import CSP


# Build a private-service configuration from test values so launch behavior can be checked
# locally.
@pytest.fixture
def render_environment():
    return {
        "RENDER": "true",
        "RENDER_EXTERNAL_URL": "https://fundme-fixture.onrender.com",
        "FUNDME_ENVIRONMENT": "production",
        "FUNDME_PROVIDER_MODE": "live",
        "FUNDME_DATABASE_HOST": "dpg-fixture-a",
        "FUNDME_DATABASE_NAME": "fundme",
        "FUNDME_DATABASE_OWNER_URL": "postgresql://owner:owner-only-password@dpg-fixture-a/fundme",
        "FUNDME_RUNTIME_DB_PASSWORD": "runtime-fixture-password-" * 2 + "/@%&+='",
        "FUNDME_AUTH_SECRET": "authentication-fixture-secret-" * 2,
        "FUNDME_EMAIL_PROVIDER": "resend",
        "FUNDME_RESEND_API_KEY": "email-fixture-never-sent",
        "FUNDME_EMAIL_FROM": "fundMe <verify@example.com>",
        "FUNDME_METRICS_TOKEN": "monitoring-fixture-secret-" * 2,
        "PGPASSWORD": "inherited-owner-password",
        "PGHOSTADDR": "203.0.113.1",
        "FORWARDED_ALLOW_IPS": "*",
    }


def test_runtime_environment_uses_private_tls_and_drops_owner_credentials(render_environment):
    cleaned = hosting.runtime_environment(render_environment)
    settings = Settings.from_environment(cleaned)
    assert settings.database_network == "render_private"
    parsed = urlsplit(settings.database_url)
    assert parsed.hostname == "dpg-fixture-a"
    assert parsed.username == "fundme_runtime"
    assert parse_qs(parsed.query) == {"sslmode": ["require"]}
    assert quote(render_environment["FUNDME_RUNTIME_DB_PASSWORD"], safe="") in settings.database_url
    assert settings.allowed_origins == ("https://fundme-fixture.onrender.com",)
    assert settings.payment_return_url == "https://fundme-fixture.onrender.com/"
    assert not settings.payment_provider and not settings.airtime_provider
    assert all(not key.startswith("PG") for key in cleaned)
    assert (
        not {"FUNDME_DATABASE_OWNER_URL", "FUNDME_RUNTIME_DB_PASSWORD", "FORWARDED_ALLOW_IPS"}
        & cleaned.keys()
    )
    assert "owner-only-password" not in str(cleaned)
    assert "owner-only-password" not in repr(settings)
    assert render_environment["FUNDME_DATABASE_OWNER_URL"].endswith("/fundme")


@pytest.mark.parametrize(
    "changes",
    [
        {"RENDER": "false"},
        {"FUNDME_ENVIRONMENT": "development"},
        {"FUNDME_DATABASE_HOST": "dpg-fixture-a.frankfurt-postgres.render.com"},
        {"FUNDME_DATABASE_HOST": "dpg-fixture-a:5432/another"},
        {"FUNDME_RUNTIME_DB_USER": "fundme_owner"},
        {"FUNDME_RUNTIME_DB_PASSWORD": "short"},
        {"FUNDME_EMAIL_PROVIDER": ""},
        {"FUNDME_RESEND_API_KEY": ""},
        {"FUNDME_EMAIL_FROM": ""},
        {"FUNDME_HOSTED_ORIGIN": "http://fundme.example"},
        {"FUNDME_HOSTED_ORIGIN": "https://fundme.example/app"},
        {"FUNDME_HOSTED_ORIGIN": "https://user:password@fundme.example"},
        {"FUNDME_DEMO_ENABLED": "true"},
        {"FUNDME_TEST_OTP": "246810"},
    ],
)
def test_render_startup_refuses_incomplete_or_unsafe_configuration(render_environment, changes):
    with pytest.raises(ValueError):
        hosting.runtime_environment({**render_environment, **changes})


def test_render_tls_exception_does_not_weaken_public_database_verification(render_environment):
    settings = Settings.from_environment(hosting.runtime_environment(render_environment))
    public_url = "postgresql://owner:fixture@database.example/fundme"
    for url in (
        public_url + "?sslmode=require",
        settings.database_url + "&hostaddr=203.0.113.1",
        settings.database_url + "&sslmode=disable",
        settings.database_url.replace("sslmode=require", "sslmode=disable"),
    ):
        with pytest.raises(ValueError):
            replace(settings, database_url=url)
    with pytest.raises(ValueError, match="verify-full"):
        replace(settings, database_network="public", database_url=public_url + "?sslmode=require")
    assert replace(
        settings, database_network="public", database_url=public_url + "?sslmode=verify-full"
    )


def test_render_launcher_replaces_process_with_clean_environment(render_environment, monkeypatch):
    monkeypatch.setattr(hosting.os, "environ", render_environment)
    monkeypatch.setattr(hosting.sys, "argv", ["hosting", "web"])
    checked, launched = [], []
    monkeypatch.setattr(hosting, "wait_for_database", lambda database: checked.append(database))
    monkeypatch.setattr(hosting.os, "execvpe", lambda *arguments: launched.append(arguments))
    hosting.main()
    assert len(checked) == len(launched) == 1
    executable, arguments, environment = launched[0]
    assert executable == arguments[0]
    assert "--no-proxy-headers" in arguments
    assert "--workers" in arguments and arguments[arguments.index("--workers") + 1] == "1"
    assert "FUNDME_DATABASE_OWNER_URL" not in environment
    assert not any(key.startswith("PG") for key in environment)
    assert checked[0].url == environment["FUNDME_DATABASE_URL"]


def test_owner_url_and_proxy_configuration_fail_closed(render_environment):
    assert hosting.render_owner_url(render_environment).endswith("?sslmode=require")
    for suffix in ("?sslmode=disable", "?hostaddr=127.0.0.1", "?sslmode=require&sslmode=disable"):
        with pytest.raises(ValueError):
            hosting.render_owner_url(
                {
                    **render_environment,
                    "FUNDME_DATABASE_OWNER_URL": render_environment["FUNDME_DATABASE_OWNER_URL"]
                    + suffix,
                }
            )
    assert "--no-proxy-headers" in hosting.web_command({"FORWARDED_ALLOW_IPS": "*"})
    for value in ("*", "0.0.0.0/0", "::/0", "192.0.2.0/24,*"):
        with pytest.raises(ValueError):
            hosting.web_command({"FUNDME_TRUSTED_PROXY_IPS": value})
    command = hosting.web_command({"PORT": "10001", "FUNDME_TRUSTED_PROXY_IPS": "192.0.2.0/24"})
    assert command[-3:] == ["--proxy-headers", "--forwarded-allow-ips", "192.0.2.0/24"]
    with pytest.raises(ValueError):
        hosting.web_command({"PORT": "80"})


@pytest.mark.parametrize("operation", ["export", "prepare-restored-store"])
def test_operator_commands_use_only_the_required_database_role(
    render_environment, monkeypatch, operation
):
    monkeypatch.setattr(hosting.os, "environ", render_environment)
    monkeypatch.setattr(hosting.sys, "argv", ["hosting", "operate", operation])
    launched = []
    monkeypatch.setattr(hosting.os, "execvpe", lambda *arguments: launched.append(arguments))
    hosting.main()
    _, command, environment = launched[0]
    assert command[-2:] == ["fundme.operations", operation]
    assert "FUNDME_DATABASE_OWNER_URL" not in environment
    assert urlsplit(environment["FUNDME_DATABASE_URL"]).username == (
        "owner" if operation == "prepare-restored-store" else "fundme_runtime"
    )


def test_migration_target_must_match_runtime_database(render_environment):
    runtime = hosting.runtime_environment(render_environment)
    changed = {
        **render_environment,
        "FUNDME_DATABASE_OWNER_URL": "postgresql://owner:fixture@dpg-another-a/fundme",
    }
    with pytest.raises(ValueError, match="same database"):
        hosting.matching_owner_url(changed, runtime["FUNDME_DATABASE_URL"])


@pytest.fixture
def web_export(tmp_path):
    directory = tmp_path / "web"
    (directory / "assets").mkdir(parents=True)
    (directory / "_expo/static/js/web").mkdir(parents=True)
    (directory / "index.html").write_text("<!doctype html><title>fundMe</title>")
    (directory / "_expo/static/js/web/index-abc123.js").write_text("/* exported app */")
    (directory / "assets/.env").write_text("private-fixture")
    secret = tmp_path / "secret.txt"
    secret.write_text("outside-the-export")
    (directory / "assets/escape.txt").symlink_to(secret)
    return directory


def test_hosted_assets_cannot_expose_files_or_replace_api_errors(tmp_path, web_export):
    settings = Settings(
        environment="test", database_path=tmp_path / "app.sqlite3", web_directory=web_export
    )
    with TestClient(create_app(settings)) as client:
        index = client.get("/")
        assert index.status_code == 200 and "<title>fundMe</title>" in index.text
        assert index.headers["content-security-policy"] == CSP
        assert index.headers["cache-control"] == "no-store"
        asset = client.get("/_expo/static/js/web/index-abc123.js")
        assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
        unchanged = client.get(
            "/_expo/static/js/web/index-abc123.js", headers={"If-None-Match": asset.headers["etag"]}
        )
        assert unchanged.status_code == 304 and "immutable" in unchanged.headers["cache-control"]
        for path in (
            "/v1/missing",
            "/.env",
            "/assets/%2Eenv",
            "/assets/escape.txt",
            "/assets/missing.js",
            "/assets/%2e%2e/secret.txt",
        ):
            response = client.get(path)
            assert response.status_code == 404
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["content-type"].startswith("application/json")
        assert client.get("/v1/config").headers["cache-control"] == "no-store"


def test_production_hosting_disables_api_docs(render_environment, web_export):
    settings = replace(
        Settings.from_environment(hosting.runtime_environment(render_environment)),
        web_directory=web_export,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/v1/auth/options").json() == {
            "channels": ["email"],
            "default_channel": "email",
        }
        for path in ("/docs", "/redoc", "/openapi.json", "/v1/demo/config"):
            assert client.get(path).status_code == 404
        assert "max-age=" in client.get("/").headers["strict-transport-security"]


def test_database_health_preserves_restore_hold_and_separate_worker_readiness(
    tmp_path, provider_settings
):
    settings = replace(provider_settings, database_path=tmp_path / "readiness.sqlite3")
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/database").status_code == 200
        assert client.get("/health/ready").json()["error"]["code"] == "worker_unavailable"
        database = client.app.state.wallet_service.database
        with database.transaction(write=True) as connection:
            mark_restored(connection)
        assert client.get("/health/database").status_code == 200
        assert client.get("/health/ready").json()["error"]["code"] == "reconciliation_required"
        with database.transaction() as connection:
            assert (
                connection.execute(
                    "SELECT value FROM operational_flags WHERE name='restore_review'"
                ).fetchone()[0]
                == "required"
            )


@pytest.fixture
def restricted_postgres():
    admin_url = os.environ.get("FUNDME_TEST_POSTGRES_URL")
    if not admin_url:
        pytest.skip("FUNDME_TEST_POSTGRES_URL enables real PostgreSQL role tests")
    identity = uuid4().hex
    database_name, owner_name, runtime_name = (
        "fundme_hosting_" + identity,
        "fundme_owner_" + identity,
        "fundme_runtime_" + identity,
    )
    password = "runtime-permissions-fixture-password-" + identity
    parsed = urlsplit(admin_url)

    def url(user):
        return urlunsplit(
            parsed._replace(
                netloc=f"{user}:{password}@{parsed.netloc.rsplit('@', 1)[-1]}",
                path="/" + database_name,
            )
        )

    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN CREATEROLE NOSUPERUSER PASSWORD {}").format(
                sql.Identifier(owner_name), sql.Literal(password)
            )
        )
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(database_name), sql.Identifier(owner_name)
            )
        )
    try:
        owner = Database(url(owner_name))
        owner.initialize()
        hosting.provision_runtime(owner, runtime_name, password)
        hosting.provision_runtime(owner, runtime_name, password)
        yield owner, Database(url(runtime_name)), runtime_name, password
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database_name))
            )
            admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(runtime_name)))
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(owner_name)))


def test_runtime_role_processes_money_without_owner_privileges(
    restricted_postgres, provider_settings
):
    owner, database, _, _ = restricted_postgres
    database.check_schema()
    _, user = register(database, provider_settings)
    fund(database, provider_settings, user.account_id)
    wallets = WalletService(database, airtime_provider="flutterwave", provider_mode="test")
    batch, _ = wallets.create_batch(user.account_id, "restricted_runtime_batch", [recipient()])
    wallets.record_verified_outcome(
        user.account_id,
        batch["items"][0]["id"],
        provider="flutterwave",
        event_id="restricted-outcome",
        outcome="successful",
    )
    assert wallets.wallet(user.account_id)["balance_minor"] == 90_000
    verify_store(database)
    for statement in (
        "CREATE TABLE forbidden (id INTEGER)",
        "CREATE TEMP TABLE forbidden (id INTEGER)",
        "CREATE SCHEMA forbidden",
        "ALTER TABLE wallets ADD COLUMN forbidden TEXT",
        "UPDATE schema_migrations SET version=99",
        "INSERT INTO operational_flags VALUES ('restore_review', 'cleared', 'fixture')",
        "UPDATE ledger_entries SET amount_minor=1",
        "DELETE FROM verified_deposits",
        "DELETE FROM webhook_inbox",
        "TRUNCATE ledger_postings CASCADE",
        "SET ROLE " + urlsplit(owner.url).username,
    ):
        with (
            database.transaction(write=True) as connection,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            connection.execute(statement)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        database.initialize()


def test_provisioning_refuses_runtime_role_privilege_drift(restricted_postgres):
    owner, _, name, password = restricted_postgres
    with psycopg.connect(os.environ["FUNDME_TEST_POSTGRES_URL"], autocommit=True) as admin:
        admin.execute(sql.SQL("GRANT pg_read_all_data TO {}").format(sql.Identifier(name)))
    with pytest.raises(ValueError, match="inherit another role"):
        hosting.provision_runtime(owner, name, password)


@pytest.fixture
def external_environment(render_environment):
    return {
        **render_environment,
        "FUNDME_DATABASE_NETWORK": "public",
        "FUNDME_DATABASE_OWNER_URL": (
            "postgresql://owner:owner-only-password@ep-fixture.eu-central-1.aws.neon.tech/"
            "fundme?sslmode=verify-full&channel_binding=require"
        ),
        "RENDER_API_KEY": "deployment-only-fixture",
    }


def test_external_database_uses_verified_tls_and_restricted_credentials(external_environment):
    cleaned = hosting.runtime_environment(external_environment)
    settings = Settings.from_environment(cleaned)
    parsed = urlsplit(settings.database_url)
    assert settings.database_network == "public"
    assert parsed.username == "fundme_runtime"
    assert parsed.hostname == "ep-fixture.eu-central-1.aws.neon.tech"
    assert parse_qs(parsed.query) == {
        "sslmode": ["verify-full"],
        "channel_binding": ["require"],
        "sslrootcert": ["system"],
    }
    assert settings.allowed_origins == ("https://fundme-fixture.onrender.com",)
    assert not {"FUNDME_DATABASE_OWNER_URL", "RENDER_API_KEY"} & cleaned.keys()
    assert "owner-only-password" not in str(cleaned)
    assert hosting.matching_owner_url(external_environment, settings.database_url)


@pytest.mark.parametrize(
    "change",
    [
        ("verify-full", "require"),
        ("ep-fixture.", "ep-fixture-pooler."),
        ("?sslmode", "/another?sslmode"),
        ("channel_binding=require", "channel_binding=require&hostaddr=127.0.0.1"),
        ("channel_binding=require", "channel_binding=require&sslrootcert=/tmp/untrusted"),
        ("channel_binding=require", "channel_binding=require&sslmode=disable"),
        ("channel_binding=require", "channel_binding=disable"),
        ("postgresql://", "https://"),
        ("owner:owner-only-password@", "owner@"),
    ],
)
def test_external_owner_connection_cannot_bypass_tls_or_redirect(external_environment, change):
    external_environment["FUNDME_DATABASE_OWNER_URL"] = external_environment[
        "FUNDME_DATABASE_OWNER_URL"
    ].replace(*change)
    with pytest.raises(ValueError):
        hosting.runtime_environment(external_environment)


def test_free_start_migrates_before_launch_and_drops_owner(external_environment, monkeypatch):
    monkeypatch.setattr(hosting.os, "environ", external_environment)
    monkeypatch.setattr(hosting.sys, "argv", ["hosting", "start"])
    events = []
    monkeypatch.setattr(hosting, "migrate", lambda *args: events.append(("migrate", args)))
    monkeypatch.setattr(hosting.os, "execvpe", lambda *args: events.append(("start", args)))
    hosting.main()
    assert [event[0] for event in events] == ["migrate", "start"]
    _, command, cleaned = events[1][1]
    assert command[-2:] == ["-m", "fundme.supervisor"]
    assert "FUNDME_DATABASE_OWNER_URL" not in cleaned
    assert "FUNDME_RUNTIME_DB_PASSWORD" not in cleaned
    assert "owner-only-password" not in str(cleaned)
    assert events[0][1][0]["FUNDME_DATABASE_OWNER_URL"]


def test_failed_migration_never_starts_hosted_processes(external_environment, monkeypatch):
    monkeypatch.setattr(hosting.os, "environ", external_environment)
    monkeypatch.setattr(hosting.sys, "argv", ["hosting", "start"])

    def fail(*_):
        raise RuntimeError("sensitive database error")

    def forbidden(*_):
        pytest.fail("Serving must not start after a failed migration")

    monkeypatch.setattr(hosting, "migrate", fail)
    monkeypatch.setattr(hosting.os, "execvpe", forbidden)
    with pytest.raises(SystemExit) as error:
        hosting.main()
    assert "sensitive database error" not in str(error.value)


# Starting the two child processes exercises the same combined API and worker entry point Render
# uses.
def test_hosted_supervisor_serves_export_and_runs_real_worker(
    restricted_postgres, render_environment, web_export, tmp_path
):
    _, database, _, _ = restricted_postgres
    environment = hosting.runtime_environment(render_environment)
    environment.update(
        {
            "FUNDME_DATABASE_URL": database.url,
            "FUNDME_DATABASE_NETWORK": "public",
            "FUNDME_WEB_DIRECTORY": str(web_export),
            "FUNDME_PAYMENT_PROVIDER": "",
            "FUNDME_AIRTIME_PROVIDER": "",
            "FUNDME_PUSH_ENABLED": "false",
        }
    )
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        environment["PORT"] = str(probe.getsockname()[1])
    # Provider calls are disabled; only PostgreSQL and loopback HTTP are used.
    environment = {"PATH": os.environ["PATH"], **environment}
    with (tmp_path / "hosted.log").open("w+") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "fundme.supervisor"],
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            # Includes three cold Python processes and the first PostgreSQL connections.
            deadline = time.monotonic() + 60
            with httpx.Client(
                base_url=f"http://127.0.0.1:{environment['PORT']}", timeout=1
            ) as client:
                while True:
                    assert process.poll() is None, "Hosted supervisor exited unexpectedly"
                    try:
                        if client.get("/health/database").status_code == 200:
                            with database.transaction() as connection:
                                heartbeat = connection.execute(
                                    "SELECT seen_at FROM worker_heartbeats WHERE name='financial'"
                                ).fetchone()
                            if heartbeat:
                                break
                    except httpx.TransportError:
                        pass
                    assert time.monotonic() < deadline, "API and worker did not become ready"
                    time.sleep(0.1)
                assert "<title>fundMe</title>" in client.get("/").text
                assert client.get("/health/ready").status_code == 200
                assert client.get("/v1/auth/options").json()["channels"] == ["email"]
                assert client.get("/v1/demo/config").status_code == 404
        finally:
            process.terminate()
            assert process.wait(timeout=25) == 0


def test_repeated_startup_migrations_preserve_money_and_restore_hold(
    restricted_postgres, provider_settings, monkeypatch
):
    owner, database, name, password = restricted_postgres
    _, user = register(database, provider_settings)
    fund(database, provider_settings, user.account_id)
    with owner.transaction(write=True) as connection:
        mark_restored(connection)
    monkeypatch.setattr(hosting, "matching_owner_url", lambda *_: owner.url)
    environment = {"FUNDME_RUNTIME_DB_USER": name, "FUNDME_RUNTIME_DB_PASSWORD": password}
    for _ in range(2):
        hosting.migrate(environment, {"FUNDME_DATABASE_URL": database.url})
    assert WalletService(database).wallet(user.account_id)["balance_minor"] == 100_000
    with database.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM verified_deposits").fetchone()[0] == 1
        assert (
            connection.execute(
                "SELECT value FROM operational_flags WHERE name='restore_review'"
            ).fetchone()[0]
            == "required"
        )
