"""Starts and stops the worker as its own process, so it outlives the chat."""

from __future__ import annotations

import fcntl
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any

from ..application.worker import run_forever
from .bootstrap import build_workers
from .config import Config

log = logging.getLogger(__name__)
MODULE = "strategy_engine.interfaces.cli"
PATIENCE = 30  # seconds to wait for a worker to start, or to finish its pass and leave


def running_pid(config: Config) -> int | None:
    """A pid file can outlive its process and the number can be reused, so check the command as well."""
    try:
        pid = int(config.worker_pid.read_text())
    except (OSError, ValueError):
        return None
    ps = ["ps", "-ww", "-p", str(pid), "-o", "command="]  # ww, or Linux cuts a long path at 80 columns
    return pid if MODULE in subprocess.run(ps, capture_output=True, text=True, check=False).stdout else None


def start(config: Config, to_file: bool = True) -> str:
    """Its log goes to a file, or on a server to the same place as everything else."""
    if pid := running_pid(config):
        return f"Worker already running (pid {pid})."
    config.home.mkdir(parents=True, exist_ok=True)
    with config.worker_log.open("a") if to_file else nullcontext() as out:
        cmd = [sys.executable, "-m", MODULE, "worker", "run"]
        env = {**os.environ, "SE_HOME": str(config.base), "SE_ACCOUNT": config.account}
        p = subprocess.Popen(cmd, stdout=out, stderr=out, start_new_session=True, env=env)
    if pid := _until(lambda: running_pid(config), lambda: p.poll() is not None):
        return f"Worker started (pid {pid}). It keeps running after this chat closes."
    return f"The worker did not start. See {config.worker_log}"


def stop(config: Config) -> str:
    """Returns once the process is gone, so a new one can't overlap with its last pass."""
    if not (pid := running_pid(config)):
        return "Worker is not running."
    os.kill(pid, signal.SIGTERM)
    if _until(lambda: running_pid(config) is None):
        return f"Worker stopped (pid {pid})."
    return f"Worker {pid} is still finishing a pass. It stops when that is done."


def _until(done: Callable[[], object], give_up: Callable[[], bool] = lambda: False) -> Any:
    end = time.monotonic() + PATIENCE
    while time.monotonic() < end:
        if found := done():
            return found
        if give_up():
            return done()
        time.sleep(0.1)
    return done()


def run(config: Config) -> None:
    """The worker process. The lock is held until the process ends, however it ends, so there is never a second."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config.home.mkdir(parents=True, exist_ok=True)
    with config.worker_lock.open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.warning("another worker holds the lock, leaving")
            return
        config.worker_pid.write_text(str(os.getpid()))
        stops: list[int] = []
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda number, _frame: stops.append(number))
        log.info("account: %s", config.account)
        loops = [
            threading.Thread(target=run_forever, args=(w, lambda: bool(stops))) for w in build_workers(config)
        ]
        for t in loops:
            t.start()
        for t in loops:
            t.join()
        config.worker_pid.unlink(missing_ok=True)
