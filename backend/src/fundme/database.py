"""Transactional storage shared by the API, workers, and operations commands.

SQLite supports local development. PostgreSQL serializes writers with a
transaction advisory lock, preserving financial ordering across processes.
Provider calls must happen outside database transactions.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

import psycopg

SCHEMA_VERSION = 7
WRITE_LOCK = 0x46554E444D45


# Allow callers to read PostgreSQL columns by name or position as they can with SQLite rows.
class Record(dict):
    """Named rows with the positional access used by sqlite3.Row."""

    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def record_factory(cursor):
    names = [column.name for column in cursor.description] if cursor.description else []
    return lambda values: Record(zip(names, values, strict=True))


class PostgresConnection:
    def __init__(self, connection: psycopg.Connection):
        self.raw = connection

    def execute(self, query: str, parameters=()):
        # Only application-owned qmark SQL is accepted, never arbitrary SQL.
        query = query.replace("%", "%%").replace("?", "%s") if parameters else query
        return self.raw.execute(query, parameters or None)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()


Connection = sqlite3.Connection | PostgresConnection


class Database:
    def __init__(self, path: Path | str) -> None:
        self.is_postgres = str(path).startswith(("postgresql://", "postgres://"))
        self.url = str(path) if self.is_postgres else ""
        self.path = None if self.is_postgres else Path(path)

    @classmethod
    def from_settings(cls, settings):
        return cls(settings.database_url or settings.database_path)

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        if self.is_postgres:
            with psycopg.connect(
                self.url,
                autocommit=True,
                row_factory=record_factory,
                connect_timeout=10,
                application_name="fundme",
                options="-c statement_timeout=30000 -c lock_timeout=15000 "
                "-c idle_in_transaction_session_timeout=30000",
            ) as raw:
                yield PostgresConnection(raw)
            return
        connection = sqlite3.connect(self.path, isolation_level=None, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
        finally:
            connection.close()

    # Apply missing migrations in order. The stored version tells the next startup where to
    # resume.
    def initialize(self) -> None:
        if self.is_postgres:
            with self.transaction(write=True) as connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS schema_migrations "
                    "(version BIGINT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
                )
                version = connection.execute(
                    "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
                ).fetchone()[0]
                migrations = (
                    "postgres/001_core.sql",
                    "postgres/002_finance.sql",
                    "postgres/003_reconciliation.sql",
                    "postgres/004_restore_guard.sql",
                    "postgres/005_wallet_funding_guard.sql",
                    "postgres/006_email_auth.sql",
                )
                if version > len(migrations):
                    raise RuntimeError("The database schema is newer than this application.")
                for number, migration in enumerate(migrations[version:], start=version + 1):
                    connection.execute(files("fundme").joinpath(migration).read_text())
                    connection.execute(
                        "INSERT INTO schema_migrations(version) VALUES (?)", (number,)
                    )
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            # Read the version under the same writer lock as every migration. Two
            # processes starting together must not apply an ALTER TABLE twice.
            connection.execute("BEGIN IMMEDIATE")
            try:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                migrations = (
                    "schema.sql",
                    "auth.sql",
                    "activity.sql",
                    "finance.sql",
                    "provider_modes.sql",
                    "restore_guard.sql",
                    "email_auth.sql",
                )
                if version > len(migrations):
                    raise RuntimeError("The database schema is newer than this application.")
                for migration in migrations[version:]:
                    pending = ""
                    for line in files("fundme").joinpath(migration).read_text().splitlines(True):
                        pending += line
                        if sqlite3.complete_statement(pending):
                            connection.execute(pending)
                            pending = ""
                    if pending.strip():
                        raise RuntimeError(f"Incomplete migration: {migration}")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    def check_schema(self) -> None:
        """Runtime roles only inspect migrations; deployment runs DDL separately."""
        with self.transaction() as connection:
            version = connection.execute(
                "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
                if self.is_postgres
                else "PRAGMA user_version"
            ).fetchone()[0]
            expected = 6 if self.is_postgres else SCHEMA_VERSION
            if version != expected:
                raise RuntimeError(
                    "Apply reviewed database migrations before starting this release."
                )

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[Connection]:
        """Run the caller's block as a unit. Each writer takes its turn before changing records."""
        with self.connection() as connection:
            if self.is_postgres:
                connection.execute(
                    "BEGIN" if write else "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY"
                )
                if write:
                    connection.execute("SELECT pg_advisory_xact_lock(?)", (WRITE_LOCK,))
            else:
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
