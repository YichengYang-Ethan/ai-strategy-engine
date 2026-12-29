"""Background process. Polls quotes, runs the engine, survives restarts because all state is in SQLite."""

from __future__ import annotations

import logging
import signal
import time

from .broker import Book, Quote
from .engine import Engine
from .kalshi import Kalshi, quote, select
from .spec import SERIES
from .store import Store

log = logging.getLogger("worker")


class Worker:
    def __init__(self, store: Store, kalshi: Kalshi):
        self.store, self.k = store, kalshi
        self.engines: dict[str, Engine] = {}

    def engine(self, league: str) -> Engine:
        if league not in self.engines:
            self.engines[league] = Engine(self.store, self._book, self.k.fee_multiplier(league))
        return self.engines[league]

    def _book(self, q: Quote) -> Book | None:
        """Fetched at the moment of the order, so the fill uses the book and not the signal quote."""
        return self.k.book(q.ticker)

    def tick(self) -> int:
        """One pass over every strategy that is active or still holds something."""
        jobs = []
        for s in self.store.strategies():
            held = self.store.positions(s["id"], open_only=True)
            if s["live_version"] and (s["status"] == "active" or held):
                jobs.append((s, self.store.spec(s["id"], s["live_version"]), held))
        seen = 0
        for league in SERIES:
            mine = [j for j in jobs if j[1].universe.league == league]
            if not mine:
                continue
            engine, markets = self.engine(league), {m["ticker"]: m for m in self.k.markets(league)}
            for _, _, held in mine:
                for p in held:  # a finished game leaves the open list, but its position still has to settle
                    if p["ticker"] not in markets:
                        markets[p["ticker"]] = self.k.market(p["ticker"])
            now = int(time.time())
            quotes = {t: quote(m, now) for t, m in markets.items()}
            for q in quotes.values():
                engine.observe(q)
            for s, spec, held in mine:
                want = [m["ticker"] for m in select(list(markets.values()), spec.universe, s["pinned_event"])]
                for t in dict.fromkeys([p["ticker"] for p in held] + want):
                    entries_on = t in want and self.store.strategy(s["id"])["status"] == "active"
                    engine.step(s["id"], s["live_version"], spec, quotes[t], entries_on)
                    seen += 1
        return seen


def run(path: str, every: float = 5.0) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    stop = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.append(1))
    worker, last = Worker(Store(path), Kalshi()), 0.0
    log.info("worker started, simulated orders only")
    while not stop:
        start = time.monotonic()
        try:
            seen = worker.tick()
            if start - last > 60:
                log.info("checked %d market(s)", seen)
                last = start
        except Exception:
            log.exception("tick failed, trying again")
        while not stop and time.monotonic() - start < every:
            time.sleep(0.2)
    log.info("worker stopped")
