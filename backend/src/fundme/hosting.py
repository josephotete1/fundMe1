"""Render startup, migrations and restricted database credentials.

Free services migrate at startup, then replace the owner process with a
supervisor for the API and worker. Neither child receives owner credentials.
Separate web/worker and pre-deploy commands remain available for paid services.
"""

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Mapping
from ipaddress import ip_network
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit

import psycopg
from psycopg import sql

from fundme.config import Settings, validate_render_database_url
from fundme.database import Database
from fundme.operations import TABLES, verify_store

READ_ONLY = ("schema_migrations", "operational_flags")
APPEND_ONLY = (
    "ledger_entries",
    "ledger_postings",
    "provider_events",
    "verified_deposits",
    "webhook_inbox",
)
MUTABLE = tuple(name for name in TABLES if name not in (*READ_ONLY, *APPEND_ONLY))


def runtime_identity(environment: Mapping[str, str]) -> tuple[str, str]:
    name = environment.get("FUNDME_RUNTIME_DB_USER", "fundme_runtime")
    password = environment.get("FUNDME_RUNTIME_DB_PASSWORD", "")
    if not re.fullmatch(r"fundme_runtime(?:_[a-z0-9_]{1,40})?", name):
        raise ValueError("Use a dedicated fundme_runtime database role.")
    if len(password) < 32 or "\x00" in password:
        raise ValueError(
            "Configure a generated runtime database password of at least 32 characters."
        )
    return name, password


def render_owner_url(environment: Mapping[str, str]) -> str:
    parsed = urlsplit(environment.get("FUNDME_DATABASE_OWNER_URL", ""))
    if parse_qs(parsed.query, keep_blank_values=True) not in ({}, {"sslmode": ["require"]}):
        raise ValueError("Use the unmodified Render internal database URL for migrations.")
    url = urlunsplit(parsed._replace(query="sslmode=require"))
    validate_render_database_url(url)
    return url


def public_owner_url(environment: Mapping[str, str]) -> str:
    """External managed PostgreSQL must verify TLS and use a direct endpoint."""
    url = environment.get("FUNDME_DATABASE_OWNER_URL", "")
    parsed = urlsplit(url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or not parsed.hostname
        or "." not in parsed.hostname
        or parsed.hostname in {"127.0.0.1", "0.0.0.0"}
        or "-pooler." in parsed.hostname
        or not parsed.username
        or not parsed.password
        or parsed.fragment
        or not re.fullmatch(r"/[A-Za-z0-9_]{1,63}", parsed.path)
        or query.get("sslmode") != ["verify-full"]
        or set(query) - {"sslmode", "channel_binding", "sslrootcert"}
        or query.get("channel_binding", ["require"]) != ["require"]
        or query.get("sslrootcert", ["system"]) != ["system"]
    ):
        raise ValueError(
            "Use a direct PostgreSQL owner URL with sslmode=verify-full; "
            "disable connection pooling in the provider's connection dialog."
        )
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise ValueError("Invalid PostgreSQL port.")
    # libpq otherwise expects ~/.postgresql/root.crt, absent on a fresh host.
    query["sslrootcert"] = ["system"]
    return urlunsplit(parsed._replace(query=urlencode(query, doseq=True)))


# Prepare the restricted environment that the API and worker inherit after database setup.
def runtime_environment(
    environment: Mapping[str, str], *, require_render: bool = True
) -> dict[str, str]:
    if require_render and environment.get("RENDER") != "true":
        raise ValueError("The Render launcher must run inside a Render service.")
    if environment.get("FUNDME_ENVIRONMENT") != "production":
        raise ValueError("Render hosting requires production configuration.")
    name, password = runtime_identity(environment)
    network = environment.get("FUNDME_DATABASE_NETWORK", "render_private")
    if network == "public":
        owner = urlsplit(public_owner_url(environment))
        authority = owner.netloc.rsplit("@", 1)[-1]
        url = urlunsplit(
            owner._replace(netloc=f"{quote(name, safe='')}:{quote(password, safe='')}@{authority}")
        )
    elif network == "render_private":
        host = environment.get("FUNDME_DATABASE_HOST", "")
        database = environment.get("FUNDME_DATABASE_NAME", "")
        if not re.fullmatch(r"dpg-[a-z0-9]+-[a-z0-9]+", host):
            raise ValueError("Configure the single-label Render internal database host.")
        if not re.fullmatch(r"[a-zA-Z0-9_]{1,63}", database):
            raise ValueError("Configure the Render database name.")
        url = (
            f"postgresql://{quote(name, safe='')}:{quote(password, safe='')}@{host}:5432/"
            f"{database}?sslmode=require"
        )
        validate_render_database_url(url)
    else:
        raise ValueError("Unknown database network.")
    origin = environment.get("FUNDME_HOSTED_ORIGIN") or environment.get("FUNDME_PUBLIC_API_URL")
    origin = origin or environment.get("RENDER_EXTERNAL_URL", "")
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or parsed.port not in {None, 443}
    ):
        raise ValueError("Configure a single HTTPS origin for the hosted app and API.")
    origin = origin.rstrip("/")
    # Do not let inherited libpq configuration override the reviewed database
    # connection. Owner credentials never reach the serving process's initial env.
    cleaned = {
        key: value
        for key, value in environment.items()
        if not key.startswith("PG")
        and key
        not in {
            "FUNDME_DATABASE_OWNER_URL",
            "FUNDME_RUNTIME_DB_PASSWORD",
            "DATABASE_URL",
            "FORWARDED_ALLOW_IPS",
            "GUNICORN_CMD_ARGS",
            "FLUTTERWAVE_PUBLIC_KEY",
            "RENDER_API_KEY",
            "RENDER_API_TOKEN",
        }
    }
    cleaned.update(
        {
            "FUNDME_DATABASE_URL": url,
            "FUNDME_DATABASE_NETWORK": network,
            "FUNDME_PUBLIC_API_URL": origin,
            "FUNDME_ALLOWED_ORIGINS": origin,
            "FUNDME_PAYMENT_RETURN_URL": origin + "/",
        }
    )
    # Fail before migrations or starting a listener if authentication/provider
    # configuration is incomplete. This does not contact any external provider.
    Settings.from_environment(cleaned)
    return cleaned


def provision_runtime(database: Database, name: str, password: str) -> None:
    """Idempotent, non-superuser provisioning on a dedicated application database."""
    runtime_identity({"FUNDME_RUNTIME_DB_USER": name, "FUNDME_RUNTIME_DB_PASSWORD": password})
    with database.transaction(write=True) as connection:
        raw = connection.raw
        owner, database_name = (
            raw.execute("SELECT current_user, current_database()").fetchone().values()
        )
        if owner == name:
            raise ValueError("Migrations require separate database-owner credentials.")
        role = raw.execute(
            "SELECT oid, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, "
            "rolcanlogin FROM pg_roles WHERE rolname=%s",
            (name,),
        ).fetchone()
        if role:
            if (
                any(
                    role[key]
                    for key in (
                        "rolsuper",
                        "rolcreatedb",
                        "rolcreaterole",
                        "rolreplication",
                        "rolbypassrls",
                    )
                )
                or not role["rolcanlogin"]
            ):
                raise ValueError("The runtime database role has unexpected privileges.")
            if (
                raw.execute(
                    "SELECT 1 FROM pg_auth_members WHERE member=%s", (role["oid"],)
                ).fetchone()
                or raw.execute(
                    "SELECT 1 FROM pg_class WHERE relowner=%s UNION ALL "
                    "SELECT 1 FROM pg_namespace WHERE nspowner=%s UNION ALL "
                    "SELECT 1 FROM pg_database WHERE datdba=%s",
                    (role["oid"], role["oid"], role["oid"]),
                ).fetchone()
            ):
                raise ValueError("The runtime role cannot own objects or inherit another role.")
        # Neon provisions roles through its control plane and rejects prehashed
        # passwords. Send the password only over a verified TLS connection there;
        # other PostgreSQL hosts continue to receive a SCRAM verifier.
        endpoint = urlsplit(database.url)
        if (endpoint.hostname or "").endswith(".neon.tech"):
            if parse_qs(endpoint.query).get("sslmode") != ["verify-full"]:
                raise ValueError("Neon role provisioning requires verified TLS.")
            credential = password
        else:
            credential = raw.pgconn.encrypt_password(
                password.encode(), name.encode(), algorithm=b"scram-sha-256"
            ).decode()
        command = (
            "ALTER ROLE {} PASSWORD {}"
            if role
            else (
                "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOREPLICATION NOBYPASSRLS PASSWORD {}"
            )
        )
        raw.execute(sql.SQL(command).format(sql.Identifier(name), sql.Literal(credential)))
        role_id = sql.Identifier(name)
        db_id = sql.Identifier(database_name)
        for statement in (
            sql.SQL("REVOKE CREATE, TEMPORARY ON DATABASE {} FROM PUBLIC").format(db_id),
            sql.SQL("REVOKE ALL ON DATABASE {} FROM {}").format(db_id, role_id),
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db_id, role_id),
            sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"),
            sql.SQL("REVOKE ALL ON SCHEMA public FROM {}").format(role_id),
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role_id),
            sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(role_id),
            sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(role_id),
        ):
            raw.execute(statement)
        for permissions, tables in (
            ("SELECT", READ_ONLY),
            ("SELECT, INSERT", APPEND_ONLY),
            ("SELECT, INSERT, UPDATE, DELETE", MUTABLE),
        ):
            raw.execute(
                sql.SQL("GRANT " + permissions + " ON {} TO {}").format(
                    sql.SQL(", ").join(sql.Identifier("public", table) for table in tables), role_id
                )
            )


# Construct the API launch arguments from the port and trusted proxy configuration.
def web_command(environment: Mapping[str, str]) -> list[str]:
    port = environment.get("PORT", "10000")
    if not port.isascii() or not port.isdigit() or not 1024 <= int(port) <= 65535:
        raise ValueError("PORT must be an unprivileged TCP port.")
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "fundme.api:create_app",
        "--factory",
        "--host",
        "0.0.0.0",
        "--port",
        port,
        "--workers",
        "1",
    ]
    proxies = environment.get("FUNDME_TRUSTED_PROXY_IPS", "").strip()
    if not proxies:
        return [*command, "--no-proxy-headers"]
    try:
        networks = [ip_network(value.strip()) for value in proxies.split(",")]
    except ValueError:
        raise ValueError(
            "Configure explicit verified proxy addresses or CIDRs; never '*'."
        ) from None
    if any(network.prefixlen == 0 for network in networks):
        raise ValueError("Trust only the verified ingress proxy networks.")
    return [*command, "--proxy-headers", "--forwarded-allow-ips", ",".join(map(str, networks))]


def wait_for_database(database: Database, timeout: float = 300) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            database.check_schema()
            return
        except (psycopg.Error, RuntimeError):
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "Database startup timed out; inspect the pre-deploy migration."
                ) from None
            time.sleep(2)


# The migration connection and the serving connection must identify the same database.
def matching_owner_url(environment: Mapping[str, str], runtime_url: str) -> str:
    owner_url = (
        public_owner_url(environment)
        if environment.get("FUNDME_DATABASE_NETWORK") == "public"
        else render_owner_url(environment)
    )
    owner, runtime = urlsplit(owner_url), urlsplit(runtime_url)
    if (owner.hostname, owner.port or 5432, owner.path) != (
        runtime.hostname,
        runtime.port or 5432,
        runtime.path,
    ):
        raise ValueError("Migration and runtime connections must use the same database.")
    return owner_url


# Set up the schema as the owner, then check it using the role that serves wallet requests.
def migrate(environment: Mapping[str, str], runtime: Mapping[str, str]) -> None:
    database = Database(runtime["FUNDME_DATABASE_URL"])
    owner = Database(matching_owner_url(environment, database.url))
    print("Applying database migrations.", flush=True)
    owner.initialize()
    print("Provisioning restricted runtime permissions.", flush=True)
    provision_runtime(owner, *runtime_identity(environment))
    database.check_schema()
    verify_store(database)
    print("Migrations, runtime permissions and financial integrity verified.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=("start", "migrate", "web", "worker", "verify", "operate")
    )
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.command != "operate" and args.arguments:
        parser.error("Extra arguments are supported only by the operate command.")
    try:
        environment = runtime_environment(os.environ)
        database = Database(environment["FUNDME_DATABASE_URL"])
        if args.command in {"start", "migrate"}:
            migrate(os.environ, environment)
            if args.command == "start":
                os.execvpe(sys.executable, [sys.executable, "-m", "fundme.supervisor"], environment)
        elif args.command == "verify":
            database.check_schema()
            print(json.dumps(verify_store(database)))
        elif args.command == "operate":
            owner_operations = {"import", "prepare-restored-store", "complete-restore-review"}
            if not args.arguments or args.arguments[0] not in {
                "verify-store",
                "export",
                *owner_operations,
            }:
                raise ValueError("Choose a documented backup, restore or audit operation.")
            if args.arguments[0] in owner_operations:
                environment["FUNDME_DATABASE_URL"] = matching_owner_url(os.environ, database.url)
            os.execvpe(
                sys.executable,
                [sys.executable, "-m", "fundme.operations", *args.arguments],
                environment,
            )
        else:
            command = (
                web_command(environment)
                if args.command == "web"
                else [sys.executable, "-m", "fundme.worker"]
            )
            # A Blueprint may start its worker before web pre-deploy completes.
            # No DDL or owner fallback is allowed in either serving process.
            wait_for_database(database)
            os.execvpe(sys.executable, command, environment)
    except (ValueError, RuntimeError, psycopg.Error):
        # Connection/SQL exceptions can contain credentials; keep deployment logs
        # free of their payloads. Run the documented configuration checks privately.
        sys.exit(
            "Render startup failed. Check configuration, database permissions and migration logs."
        )


if __name__ == "__main__":
    main()
