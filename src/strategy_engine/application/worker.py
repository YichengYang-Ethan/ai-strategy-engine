"""The background loop. It holds no state of its own, so it can be killed and restarted at any time."""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from ..domain import journal
from ..domain.calendar import SCAN_WINDOW, seconds_since_scan, trading_day
from ..domain.market import League, Quote, Venue
from ..domain.records import Heartbeat, Mark, Strategy, StrategyStatus
from ..domain.strategy import StrategySpec
from ..ports import Clock, MarketData, ScoreFeed, SourceUnavailable, StrategyStore
from .desk import PAPER, Account, Block, desk_for
from .engine import Engine
from .snapshots import Snapshots, select

log = logging.getLogger(__name__)
WHOLE_SCAN = "*"  # the scan record that stands for the scan as a whole
ABSENT = 300  # seconds without a pass before the user is told


Place = tuple[Venue, League]


@dataclass(frozen=True, slots=True)
class Job:
    """One strategy in one venue and league. An edit can leave positions in a place it no longer trades."""

    strategy: Strategy
    version: int
    spec: StrategySpec
    activated_at: int
    watched: list[str]  # markets it holds, or has an unanswered order in
    trades: bool  # it may enter new positions here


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
        self._unread: set[tuple[int, str]] = set()  # held markets the user knows can't be read
        self._down: set[Place] = set()
        self._engine = Engine(
            store, lambda q: venues[q.market.venue].book(q.market), desk_for(account, store, clock)
        )

    def tick(self) -> int:
        """One pass over every strategy that is active or still holds something. Returns markets checked."""
        jobs, checked = self._jobs(), dict.fromkeys(self._venues, 0)
        failed: set[Venue] = set()
        for (venue, league), here in jobs.items():
            try:
                checked[venue] += self._pass(venue, league, here)
                if (venue, league) in self._down:
                    self._down.remove((venue, league))
                    log.info("%s %s answers again", venue, league)
            except SourceUnavailable as e:  # expected now and then. One line, not one every five seconds
                if (venue, league) not in self._down:
                    self._down.add((venue, league))
                    log.warning("%s %s does not answer, trying again every pass: %s", venue, league, e)
                failed.add(venue)
            except Exception:  # one venue being down must not stop exits on the other
                log.exception("pass failed for %s %s, trying again", venue, league)
                failed.add(venue)
        for venue in checked.keys() - failed:  # a pass that failed is not a sign of life
            self._note_absence(venue, [j for (v, _), here in jobs.items() if v == venue for j in here])
            self._store.beat(venue, Heartbeat(self._clock(), checked[venue]))
        return sum(checked.values())

    def _jobs(self) -> dict[Place, list[Job]]:
        out: dict[Place, list[Job]] = defaultdict(list)
        tickets = self._store.open_tickets()
        for s in self._store.strategies():
            if s.live_version is None:
                continue
            held: dict[Place, list[str]] = defaultdict(list)
            for p in self._store.positions(s.id, open_only=True):
                held[p.venue, p.league].append(p.market_id)
            for t in tickets:
                if t.strategy_id == s.id:
                    held[t.venue, t.league].append(t.market_id)
            v = self._store.version(s.id, s.live_version)
            home = (v.spec.universe.venue, v.spec.universe.league)
            for place in dict.fromkeys([home, *held]):
                watched, trades = held.get(place, []), place == home and s.status is StrategyStatus.ACTIVE
                if place[0] in self._venues and (watched or trades):
                    out[place].append(Job(s, v.number, v.spec, v.activated_at or 0, watched, trades))
        return out

    def _pass(self, venue: Venue, league: League, jobs: list[Job]) -> int:
        now = self._clock()
        held = [m for j in jobs for m in j.watched]
        quotes = self._snapshots[venue].take(league, [j.spec for j in jobs], held, now)
        by_id = {q.market.id: q for q in quotes}
        for q in quotes:
            self._engine.observe(q)
        self._store.save_marks([Mark(m, now, by_id[m].bid) for m in dict.fromkeys(held) if m in by_id])
        for j in jobs:  # everybody's exits come before anybody's entries
            self._note_unread(j, by_id, now)
            for m in j.watched:
                if m in by_id:
                    self._step(j, by_id[m], entries_on=False)
        checked = sum(self._look_for_entries(j, quotes, now) for j in jobs)
        self._report_blocked(now)
        return checked

    def _look_for_entries(self, job: Job, quotes: list[Quote], now: int) -> int:
        """Returns how many markets the strategy was checked on, the ones it holds included."""
        if not job.trades:
            return len(job.watched)
        wanted = select(quotes, job.spec.universe, job.strategy.pinned_event)
        self._note_scan(job, now, len(wanted))
        fresh = [q for q in wanted if q.market.id not in job.watched]
        for q in fresh:
            if self._store.strategy(job.strategy.id).status is not StrategyStatus.ACTIVE:
                break  # an entry or a loss a moment ago paused it
            self._step(job, q, entries_on=True)
        return len(job.watched) + len(fresh)

    def _step(self, job: Job, q: Quote, entries_on: bool) -> None:
        try:
            self._engine.step(job.strategy.id, job.version, job.spec, q, entries_on)
        except Exception:  # one market must not stop the rest
            log.exception("strategy %s failed on %s, trying again", job.strategy.id, q.market.id)

    def _note_unread(self, job: Job, by_id: Mapping[str, Quote], now: int) -> None:
        """Tell the user once when a held market can't be read, because its exits are not being checked."""
        for m in job.watched:
            key = (job.strategy.id, m)
            if m in by_id:
                self._unread.discard(key)
            elif key not in self._unread:
                self._unread.add(key)
                self._store.log(job.strategy.id, now, "no price", f"{m} can't be read, so its exits wait")

    def _note_absence(self, venue: Venue, jobs: list[Job]) -> None:
        """A closed laptop, a crash or a venue that was down leaves a hole. Rules may have come true in it."""
        now, beat = self._clock(), self._store.heartbeats().get(venue)
        if beat is None or now - beat.ts <= ABSENT:
            return
        for j in jobs:
            if j.activated_at < beat.ts:
                text = f"nothing was checked for {(now - beat.ts) // 60} min"
                self._store.log(j.strategy.id, now, "worker was away", text)

    def _report_blocked(self, now: int) -> None:
        """Tell the user once per market when the rule came true and a limit stopped the entry."""
        for key in self._engine.blocked.keys() - self._told:
            sid, market_id, reason = key
            self._store.log(sid, now, journal.SKIPPED, journal.held_back(market_id, reason))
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
        try:
            checked = worker.tick()
            if start - last_note > 60:
                log.info("checked %d market(s)", checked)
                last_note = start
        except Exception:  # a locked database, say. Stopping would leave positions without exits
            log.exception("pass failed, trying again")
        while not stopped() and time.monotonic() - start < every:
            time.sleep(0.2)
    log.info("worker stopped")
