"""Background process ownership and crash recovery, with temporary child processes."""

import json
from pathlib import Path
import sys
import threading
import time

from scripts.web_service import paths, run_supervisor, stop_supervisor, supervisor_running


def wait_until(predicate, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if predicate():
                return
        except (OSError, ValueError):
            pass
        time.sleep(.02)
    raise AssertionError("Timed out waiting for supervisor")


def test_worker_crash_restarts_and_stop_prevents_further_restarts(tmp_path):
    # First child crashes. The next one runs until it receives the managed stop file.
    script = """
import pathlib, time, sys
root = pathlib.Path.cwd()
counter = root / 'counter.txt'
value = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(value))
if value == 1:
    sys.exit(9)
while not (root / 'data/run/web.stop').exists():
    time.sleep(.02)
"""
    thread = threading.Thread(target=run_supervisor, kwargs={
        "root": tmp_path, "command": [sys.executable, "-c", script],
        "interval": .02, "retry_delay": .03,
    })
    thread.start()
    try:
        wait_until(lambda: (tmp_path / "counter.txt").read_text() == "2")
        assert supervisor_running(tmp_path)
        state = json.loads(paths(tmp_path)[2].read_text())
        assert state["child_pid"] and state["status"] == "running"
        # Repeated starts cannot create a second supervisor or second worker.
        assert run_supervisor(tmp_path, command=[sys.executable, "-c", "raise Exception('duplicate')"]) == 0
        assert stop_supervisor(tmp_path, timeout=5)
    finally:
        paths(tmp_path)[1].touch()
        thread.join(8)
    assert not thread.is_alive()
    assert not supervisor_running(tmp_path)
    assert (tmp_path / "counter.txt").read_text() == "2"
    assert json.loads(paths(tmp_path)[2].read_text())["status"] == "stopped"


def test_stale_state_file_does_not_claim_a_live_supervisor(tmp_path):
    state = paths(tmp_path)[2]
    state.write_text('{"supervisor_pid":123,"status":"running"}')
    assert not supervisor_running(tmp_path)
    assert stop_supervisor(tmp_path, timeout=.1)
