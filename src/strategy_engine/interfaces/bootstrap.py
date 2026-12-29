"""The one place that picks concrete adapters. Adding a venue means adding it to venues()."""

from __future__ import annotations

import time
from collections.abc import Callable

from ..adapters.codex import CodexCli
from ..adapters.espn import Espn
from ..adapters.history_cache import CachedHistory
from ..adapters.kalshi import Kalshi
from ..adapters.polymarket import Polymarket
from ..adapters.sqlite_store import SqliteStore
from ..application.service import Service
from ..application.worker import Worker
from ..domain.market import Venue
from ..ports import MarketData
from .config import Config


def now() -> int:
    return int(time.time())


def venues(config: Config) -> dict[Venue, MarketData]:
    adapters: list[MarketData] = [Kalshi(), Polymarket()]
    return {a.venue: CachedHistory(a, config.history) for a in adapters}


def build_service(config: Config) -> Service:
    return service_factory(config)()


def service_factory(config: Config) -> Callable[[], Service]:
    """For the web server: one store per request, everything else shared."""
    config.home.mkdir(parents=True, exist_ok=True)
    SqliteStore(config.database).close()  # create the tables once, before requests arrive side by side
    data, scores, model = venues(config), Espn(), CodexCli()
    return lambda: Service(SqliteStore(config.database), data, scores, model, now, SqliteStore)


def build_worker(config: Config) -> Worker:
    return Worker(SqliteStore(config.database), venues(config), Espn(), now)
