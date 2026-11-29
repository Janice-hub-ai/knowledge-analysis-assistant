"""Small local supervisor; keeps the HTTP worker independent of terminal lifetime."""

from __future__ import annotations

import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]


class InstanceLock:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = path.open("a+b")
        if self.handle.seek(0, 2) == 0:
            self.handle.write(b"0")
            self.handle.flush()
        self.handle.seek(0)

    def acquire(self) -> bool:
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def close(self):
        self.handle.close()  # Closing releases the OS lock even after a crash.


def paths(root: Path):
    directory = root / "data/run"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "web.lock", directory / "web.stop", directory / "web-state.json"


def backend_ready(port: int) -> bool:
    try:
        with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{port}/api/v1/health", timeout=2) as response:
            value = json.load(response)
            return value.get("status") == "ok" and "admin_url" in value
    except (OSError, ValueError):
        return False


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def supervisor_running(root: Path) -> bool:
    lock = InstanceLock(paths(root)[0])
    try:
        return not lock.acquire()
    finally:
        lock.close()


def service_status(root: Path = ROOT, port: int = 8000) -> dict:
    state_file = paths(root)[2]
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    return {**state, "supervisor_running": supervisor_running(root),
            "backend_ready": backend_ready(port), "url": f"http://localhost:{port}/"}


def run_supervisor(root: Path = ROOT, port: int = 8000, *, command: list[str] | None = None,
                   interval: float = 1., retry_delay: float = 3.) -> int:
    lock_file, stop_file, state_file = paths(root)
    lock = InstanceLock(lock_file)
    if not lock.acquire():
        lock.close()
        return 0
    logs = root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"web_supervisor.{os.getpid()}")
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(logs / "web-supervisor.log", maxBytes=1_000_000,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    stop_file.unlink(missing_ok=True)
    worker = None

    def record(status: str):
        temporary = state_file.with_suffix(".tmp")
        temporary.write_text(json.dumps({"supervisor_pid": os.getpid(),
            "child_pid": worker.pid if worker is not None and worker.poll() is None else None,
            "port": port, "status": status, "updated_at": time.time()}), encoding="utf-8")
        for attempt in range(5):
            try:
                temporary.replace(state_file)
                break
            except PermissionError:
                # A concurrent status reader may briefly hold the destination on Windows.
                if attempt == 4:
                    logger.warning("Unable to update status file; worker supervision continues")
                else:
                    time.sleep(.05)

    try:
        logger.info("Background supervisor started, port %s", port)
        record("starting")
        while not stop_file.exists():
            # Do not start a second application against the same history DB when a
            # foreground server already owns the port. Take over after it exits.
            if command is None and port_in_use(port):
                record("monitoring_existing_server")
                time.sleep(interval)
                continue
            try:
                argv = command or [str(root / ".venv/Scripts/python.exe"),
                    str(root / "scripts/start_web.py"), "--port", str(port), "--stop-file", str(stop_file)]
                with (logs / "web-worker.log").open("ab") as output:
                    worker = subprocess.Popen(argv, cwd=root, stdin=subprocess.DEVNULL,
                        stdout=output, stderr=output, close_fds=True,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                    record("running")
                    logger.info("HTTP worker started: pid %s", worker.pid)
                    while worker.poll() is None and not stop_file.exists():
                        time.sleep(interval)
                    if stop_file.exists():
                        try:
                            worker.wait(timeout=20)
                        except subprocess.TimeoutExpired:
                            worker.terminate()
                            worker.wait(timeout=5)
                        break
                    logger.warning("HTTP worker exited with code %s; restarting", worker.returncode)
            except OSError:
                logger.exception("Unable to start HTTP worker; retrying")
            deadline = time.monotonic() + retry_delay
            while time.monotonic() < deadline and not stop_file.exists():
                time.sleep(min(interval, max(0., deadline - time.monotonic())))
    finally:
        if worker is not None and worker.poll() is None:
            worker.terminate()
            worker.wait(timeout=5)
        record("stopped")
        logger.info("Background supervisor stopped")
        handler.close()
        logger.removeHandler(handler)
        lock.close()
    return 0


def stop_supervisor(root: Path = ROOT, timeout: float = 30.) -> bool:
    if not supervisor_running(root):
        return True
    paths(root)[1].touch()
    deadline = time.monotonic() + timeout
    while supervisor_running(root) and time.monotonic() < deadline:
        time.sleep(.3)
    return not supervisor_running(root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "status", "stop"])
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.action == "run":
        return run_supervisor(port=args.port)
    if args.action == "stop" and not stop_supervisor():
        return 1
    print(json.dumps(service_status(port=args.port), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
