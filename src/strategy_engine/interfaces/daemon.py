"""Starts and stops the worker as its own process, so it outlives the chat."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys

from ..application.worker import run_forever
from .bootstrap import build_worker
from .config import Config

MODULE = "strategy_engine.interfaces.cli"


def running_pid(config: Config) -> int | None:
    """A pid file can outlive its process and the number can be reused, so check the command as well."""
    try:
        pid = int(config.worker_pid.read_text())
    except (OSError, ValueError):
        return None
    ps = ["ps", "-p", str(pid), "-o", "command="]
    return pid if MODULE in subprocess.run(ps, capture_output=True, text=True, check=False).stdout else None


def start(config: Config) -> str:
    if pid := running_pid(config):
        return f"Worker already running (pid {pid})."
    config.home.mkdir(parents=True, exist_ok=True)
    with config.worker_log.open("a") as out:
        cmd = [sys.executable, "-m", MODULE, "worker", "run"]
        env = {**os.environ, "SE_HOME": str(config.base), "SE_ACCOUNT": config.account}
        p = subprocess.Popen(cmd, stdout=out, stderr=out, start_new_session=True, env=env)
    config.worker_pid.write_text(str(p.pid))
    return f"Worker started (pid {p.pid}). It keeps running after this chat closes."


def stop(config: Config) -> str:
    if pid := running_pid(config):
        os.kill(pid, signal.SIGTERM)
        config.worker_pid.unlink()
        return f"Worker stopped (pid {pid})."
    return "Worker is not running."


def run(config: Config) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stops: list[int] = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda number, _frame: stops.append(number))
    logging.getLogger(__name__).info("account: %s", config.account)
    run_forever(build_worker(config), lambda: bool(stops))
