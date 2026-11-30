import os
import signal
import subprocess
import sys
import time

import pytest

from fundme import supervisor


# Use a child process's signal file to synchronize the test with startup before forcing
# shutdown.
def wait_for_file(path, process):
    deadline = time.monotonic() + 10
    while not path.exists():
        assert process.poll() is None, "Supervisor stopped before children were ready"
        assert time.monotonic() < deadline, "Child startup timed out"
        time.sleep(0.05)


@pytest.mark.parametrize("stop_method", ["worker_exit", "terminate"])
def test_supervisor_stops_both_processes_on_failure_or_shutdown(tmp_path, stop_method):
    child = tmp_path / "child.py"
    child.write_text(
        "import os, signal, sys, time\n"
        "from pathlib import Path\n"
        "path = Path(sys.argv[1])\n"
        "def stop(*args):\n"
        "    path.with_suffix('.stopped').write_text('terminated')\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        "path.write_text(str(os.getpid()))\n"
        "while not path.with_suffix('.exit').exists(): time.sleep(0.05)\n"
    )
    api, worker = tmp_path / "api.ready", tmp_path / "worker.ready"
    commands = [[sys.executable, str(child), str(path)] for path in (worker, api)]
    program = (
        "import os, sys\nfrom fundme.supervisor import supervise\n"
        f"sys.exit(supervise({commands!r}, os.environ))\n"
    )
    process = subprocess.Popen([sys.executable, "-c", program])
    try:
        wait_for_file(api, process)
        wait_for_file(worker, process)
        if stop_method == "worker_exit":
            worker.with_suffix(".exit").write_text("stop")
        else:
            process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=10) == (1 if stop_method == "worker_exit" else 0)
        assert api.with_suffix(".stopped").exists()
        if stop_method == "terminate":
            assert worker.with_suffix(".stopped").exists()
        for path in (api, worker):
            with pytest.raises(ProcessLookupError):
                os.kill(int(path.read_text()), 0)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=25)


def test_failure_to_launch_second_process_stops_first(tmp_path):
    pid = tmp_path / "child.pid"
    # Popen succeeds for the first child, then fails before the second is started.
    with pytest.raises(FileNotFoundError):
        supervisor.supervise(
            [
                [
                    sys.executable,
                    "-c",
                    f"import os,time;open({str(pid)!r},'w').write(str(os.getpid()));time.sleep(60)",
                ],
                [str(tmp_path / "missing-command")],
            ],
            os.environ,
        )
    if pid.exists():
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)


def test_supervisor_rejects_owner_credentials(monkeypatch):
    monkeypatch.setenv("FUNDME_DATABASE_OWNER_URL", "owner-credentials")
    with pytest.raises(SystemExit, match="remove owner credentials"):
        supervisor.main()
