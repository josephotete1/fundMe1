"""Run the API and durable worker together on a single Render web service."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence

import psycopg

from fundme.config import Settings
from fundme.database import Database
from fundme.hosting import web_command


# Monitor the API and worker together. When one exits, stop its sibling so the host can restart
# both.
def supervise(commands: Sequence[Sequence[str]], environment: Mapping[str, str]) -> int:
    """Stop both children on shutdown or failure so the host can restart them."""
    stopped = False
    children: list[subprocess.Popen] = []

    def stop(*_):
        nonlocal stopped
        stopped = True

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        for command in commands:
            if stopped:
                break
            children.append(subprocess.Popen(command, env=dict(environment)))
        while not stopped:
            if any(child.poll() is not None for child in children):
                print("A fundMe process exited; stopping the service for restart.", flush=True)
                return 1
            time.sleep(0.25)
        return 0
    finally:
        # Render sends SIGTERM before stopping/sleeping an instance. Allow a
        # bounded grace period; interrupted jobs are recovered from their leases.
        for child in children:
            if child.poll() is None:
                child.terminate()
        deadline = time.monotonic() + 20
        for child in children:
            try:
                child.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main() -> None:
    if "FUNDME_DATABASE_OWNER_URL" in os.environ or "FUNDME_RUNTIME_DB_PASSWORD" in os.environ:
        sys.exit("Use python -m fundme.hosting start to remove owner credentials first.")
    try:
        settings = Settings.from_environment()
        if settings.environment != "production":
            sys.exit("The hosted supervisor requires production configuration.")
        Database.from_settings(settings).check_schema()
        result = supervise(
            [[sys.executable, "-m", "fundme.worker"], web_command(os.environ)], os.environ
        )
    except (ValueError, RuntimeError, psycopg.Error, OSError):
        sys.exit("Hosted processes could not start. Check database availability and configuration.")
    sys.exit(result)


if __name__ == "__main__":
    main()
