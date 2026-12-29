"""The background loop. It holds no state of its own, so it can be killed and restarted at any time."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from ..domain.calendar import SCAN_WINDOW, seconds_since_scan, trading_day
from ..domain.market import League, Quote, Venue
from ..domain.records import Heartbeat, Mark, Strategy, StrategyStatus
from ..domain.strategy import StrategySpec
from ..ports import Clock, MarketData, ScoreFeed, StrategyStore
from .desk import PAPER, Account, Block, desk_for
from .engine import Engine
from .snapshots import Snapshots, select

log = logging.getLogger(__name__)
WHOLE_SCAN = "*"  # the scan record that stands for the scan as a whole


@dataclass(frozen=True, slots=True)
class Job:
    strategy: Strategy
    version: int
    spec: StrategySpec
    activated_at: int
    watched: list[str]  # markets it holds, or has an unanswered order in


class Worker:
    def __init__(
        self,
        store: StrategyStore,
        venues: Mapping[Venue, MarketData],
        scores: ScoreFeed,
        clock: Clock,
        account: Account = PAPER,
    ):
        self._store, self._venues, self._clock = store, venues, clock
        self._snapshots = {v: Snapshots(data, scores) for v, data in venues.items()}
        self._told: set[tuple[int, str, Block]] = set()
        self._engine = Engine(
            store, lambda q: venues[q.market.venue].book(q.market), desk_for(account, store, clock)
        )

    def tick(self) -> int:
        """One pass over every strategy that is active or still holds something. Returns markets checked."""
        checked = 0
        for (venue, league), jobs in self._jobs().items():
            try:
                checked += self._pass(venue, league, jobs)
            except Exception:  # one venue being down must not stop exits on the other
                log.exception("pass failed for %s %s, trying again", venue, league)
        self._store.beat(Heartbeat(self._clock(), checked))
        return checked

    def _jobs(self) -> dict[tuple[Venue, League], list[Job]]:
        out: dict[tuple[Venue, League], list[Job]] = defaultdict(list)
        tickets = self._store.open_tickets()
        for s in self._store.strategies():
            watched = [p.market_id for p in self._store.positions(s.id, open_only=True)]
            watched += [t.market_id for t in tickets if t.strategy_id == s.id]
            if s.live_version is None or not (s.status is StrategyStatus.ACTIVE or watched):
                continue
            v = self._store.version(s.id, s.live_version)
            u = v.spec.universe
            out[u.venue, u.league].append(Job(s, v.number, v.spec, v.activated_at or 0, watched))
        return out

    def _pass(self, venue: Venue, league: League, jobs: list[Job]) -> int:
        now = self._clock()
        held = [m for j in jobs for m in j.watched]
        quotes = self._snapshots[venue].take(league, [j.spec for j in jobs], held, now)
        by_id = {q.market.id: q for q in quotes}
        for q in quotes:
            self._engine.observe(q)
        self._store.save_marks([Mark(m, now, by_id[m].bid) for m in dict.fromkeys(held)])
        checked = sum(self._run(j, quotes, by_id, now) for j in jobs)
        self._report_blocked(now)
        return checked

    def _run(self, job: Job, quotes: list[Quote], by_id: dict[str, Quote], now: int) -> int:
        sid = job.strategy.id
        wanted = [q.market.id for q in select(quotes, job.spec.universe, job.strategy.pinned_event)]
        if job.strategy.status is StrategyStatus.ACTIVE:
            self._note_scan(job, now, len(wanted))
        markets = list(dict.fromkeys(job.watched + wanted))
        for m in markets:
            active = self._store.strategy(sid).status is StrategyStatus.ACTIVE
            self._engine.step(sid, job.version, job.spec, by_id[m], entries_on=active and m in wanted)
        return len(markets)

    def _report_blocked(self, now: int) -> None:
        """Tell the user once per market when the rule came true and a limit stopped the entry."""
        for key in self._engine.blocked.keys() - self._told:
            sid, market_id, reason = key
            self._store.log(sid, now, "skipped", f"{market_id}: {reason}")
            self._told.add(key)

    def _note_scan(self, job: Job, now: int, markets: int) -> None:
        """One log line per scan, and one if the worker was not running when it was due."""
        late = seconds_since_scan(job.spec.schedule, now) if job.spec.schedule else None
        if late is None or late < 0 or job.activated_at > now - late + SCAN_WINDOW:
            return
        day = trading_day(now)
        if self._store.claim_scan(job.strategy.id, day, WHOLE_SCAN):
            if late < SCAN_WINDOW:
                self._store.log(job.strategy.id, now, "scan", f"{day}, {markets} open markets")
            else:
                text = f"{day}, worker was not running in time"
                self._store.log(job.strategy.id, now, "scan missed", text)


def run_forever(worker: Worker, stopped: Callable[[], bool], every: float = 5.0) -> None:
    log.info("worker started")
    last_note = float("-inf")
    while not stopped():
        start = time.monotonic()
        checked = worker.tick()
        if start - last_note > 60:
            log.info("checked %d market(s)", checked)
            last_note = start
        while not stopped() and time.monotonic() - start < every:
            time.sleep(0.2)
    log.info("worker stopped")
