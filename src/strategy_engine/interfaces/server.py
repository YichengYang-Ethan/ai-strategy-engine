"""`se serve`: the page and the worker on a server, behind a password, with the worker restarted if it dies."""

from __future__ import annotations

import logging
import signal
import sys
import threading

import uvicorn

from ..domain.account import AccountKind
from . import daemon
from .bootstrap import build_board, service_factory
from .config import Config
from .web.app import create_app

log = logging.getLogger(__name__)
LOOK_EVERY = 5.0  # seconds between two looks at the worker
SHORTEST_PASSWORD = 16


def refusal(config: Config) -> str:
    """Why this should not be reachable from a network, or nothing."""
    if config.account is AccountKind.LIVE:
        return "The live account runs on your own machine only."
    if len(config.password) < SHORTEST_PASSWORD:
        return f"Set SE_PASSWORD to at least {SHORTEST_PASSWORD} characters. Anyone who reaches the page can use it."
    return ""


def keep_alive(config: Config, stopping: threading.Event, every: float = LOOK_EVERY) -> None:
    """A worker that died is started again. It reads its positions back, so nothing is bought twice."""
    while not stopping.is_set():
        if daemon.running_pid(config) is None:
            log.warning("no worker is running, starting one")
            daemon.start(config, to_file=False)
        stopping.wait(every)


def serve(config: Config, host: str, port: int) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = create_app(config, service_factory(config), build_board(config), password=config.password)
    signal.signal(
        signal.SIGTERM, lambda *_: sys.exit(0)
    )  # uvicorn hands the signal on, and the worker must stop too
    stopping = threading.Event()
    watch = threading.Thread(target=keep_alive, args=(config, stopping), daemon=True)
    watch.start()
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        stopping.set()
        watch.join()
        log.info(daemon.stop(config))
