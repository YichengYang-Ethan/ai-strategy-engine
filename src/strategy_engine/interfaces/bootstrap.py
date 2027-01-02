"""The one place that picks concrete adapters. Adding a venue means adding it to venues()."""

from __future__ import annotations

import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx

from ..adapters import permit_file
from ..adapters.codex import CodexCli
from ..adapters.espn import Espn
from ..adapters.history_cache import CachedHistory
from ..adapters.http import JsonClient
from ..adapters.kalshi import PER_SECOND, Kalshi
from ..adapters.kalshi_orders import DEMO, LIVE, ROOT, KalshiOrders, KeyProblem
from ..adapters.pace import SharedPace
from ..adapters.polymarket import CLOB, DATA, GAMMA, Polymarket
from ..adapters.sqlite_store import SqliteStore
from ..application.board import Board
from ..application.desk import PAPER, Account
from ..application.service import Service
from ..application.worker import Worker
from ..domain.account import AccountKind, Permit
from ..domain.market import Venue
from ..ports import MarketData
from .config import Config

WORKER_TIMEOUT, WORKER_TRIES = 5.0, 3  # it comes back in five seconds anyway, so don't wait long
DEMO_PERMIT = Permit(per_order=Decimal(100), per_day=Decimal(1000), until=None)  # mock funds


def now() -> int:
    return int(time.time())


def venues(config: Config, **patience: Any) -> dict[Venue, MarketData]:
    """Orders can only be placed on Kalshi, so the other accounts see nothing else."""

    def client(url: str, per_second: float) -> JsonClient:
        return JsonClient(url, per_second, pace=SharedPace(httpx.URL(url).host), **patience)

    adapters: list[MarketData]
    match config.account:
        case AccountKind.PAPER:
            books = Polymarket(client(GAMMA, 10), client(CLOB, 10), client(DATA, 10))
            adapters = [Kalshi(client(LIVE + ROOT, PER_SECOND)), books]
        case AccountKind.DEMO:
            adapters = [Kalshi(client(DEMO + ROOT, PER_SECOND), past=client(LIVE + ROOT, PER_SECOND))]
        case AccountKind.LIVE:
            adapters = [Kalshi(client(LIVE + ROOT, PER_SECOND))]
    return {a.venue: CachedHistory(a, config.history) for a in adapters}


def account(config: Config) -> Account:
    if config.account is AccountKind.PAPER:
        return PAPER
    demo = config.account is AccountKind.DEMO

    def permit() -> Permit | None:
        return DEMO_PERMIT if demo else permit_file.read(config.permit)

    try:
        exchange = KalshiOrders.from_files(DEMO if demo else LIVE, config.key_id, config.private_key)
    except KeyProblem as e:
        how = f"In a terminal: uv run se --account {config.account} add-key FILE"
        return Account(config.account, None, permit, f"{e}. {how}")
    return Account(config.account, exchange, permit)


def build_board(config: Config) -> Board:
    return Board(venues(config), Espn(), now)


def build_service(config: Config) -> Service:
    return service_factory(config)()


def service_factory(config: Config) -> Callable[[], Service]:
    """For the web server: one store per request, everything else shared."""
    config.home.mkdir(parents=True, exist_ok=True)
    SqliteStore(config.database).close()  # create the tables once, before requests arrive side by side
    data, scores, model, trades = venues(config), Espn(), CodexCli(), account(config)
    return lambda: Service(SqliteStore(config.database), data, scores, model, now, SqliteStore, trades)


def build_workers(config: Config) -> list[Worker]:
    """One per venue, each with its own connections, so a slow venue holds up nobody else's exits."""
    data = venues(config, timeout=WORKER_TIMEOUT, attempts=WORKER_TRIES)
    return [
        Worker(SqliteStore(config.database), {v: d}, Espn(), now, account(config)) for v, d in data.items()
    ]
