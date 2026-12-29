"""Replay finished games, minute by minute, through the live engine."""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import pairwise

from ..domain.calendar import seconds_since_scan, trading_day
from ..domain.game import GameHistory
from ..domain.market import Bar, Book, Quote, last_mid
from ..domain.records import Position, StrategyStatus
from ..domain.strategy import Schedule, StrategySpec
from ..ports import MarketData, ScoreFeed, StrategyStore
from .engine import Engine

D = Decimal
DEEP = D(1_000_000)  # history has no depth, so assume the order fits
FILL_WITHIN = 300  # act on one bar, fill on the next, if it comes within this many seconds
CARRY = 3600  # how old a quote may be when a scan is due


@dataclass(frozen=True, slots=True)
class Replay:
    """One finished market."""

    final: Quote
    bars: list[Bar]
    game: GameHistory | None = None


@dataclass(frozen=True, slots=True)
class Result:
    games: int
    quotes: int
    trades: list[Position]
    skipped: list[str]
    volume_ignored: bool
    history_limits: str
    blocked: dict[str, int]  # reason -> markets in which it stopped an entry

    @property
    def pnl(self) -> Decimal:
        return sum((t.pnl for t in self.trades), D(0))

    @property
    def winners(self) -> int:
        return sum(t.pnl > 0 for t in self.trades)


def load(venue: MarketData, scores: ScoreFeed, spec: StrategySpec, games: int) -> list[Replay]:
    # A team plays only some of the league's games, so look further back for one team.
    team = spec.universe.team
    settled = venue.settled(spec.universe.league, games * 16 if team else games)
    chosen = [q for q in settled if not team or q.market.team == team]
    events = list(dict.fromkeys(q.market.event_id for q in chosen))[:games]
    chosen = [q for q in chosen if q.market.event_id in events]
    one_each = {q.market.event_id: q.market for q in chosen}
    with ThreadPoolExecutor(4) as pool:
        bars = pool.map(lambda q: venue.history(q.market, q.market.opened_at, q.market.closed_at), chosen)
        past: dict[str, GameHistory | None] = dict.fromkeys(events)
        if spec.needs_game:
            found = pool.map(lambda e: scores.history(one_each[e], spec.needs_halftime), events)
            past = dict(zip(events, found, strict=True))
        return [Replay(q, b, past[q.market.event_id]) for q, b in zip(chosen, bars, strict=True)]


def run(spec: StrategySpec, data: list[Replay], store: StrategyStore, *, history_limits: str = "") -> Result:
    """`store` must be empty. It holds the simulated positions of this run."""
    ticks: list[Quote] = []
    books: dict[tuple[str, int], Book] = {}
    skipped = []
    for replay in data:
        quotes = _quotes(replay, spec, books)
        if quotes:
            ticks += quotes
        else:
            skipped.append(replay.final.market.id)
    ticks.sort(key=lambda q: (q.ts, q.game.start if q.game else 0, q.market.id))

    # History has no rolling 24h volume, so that one filter can't be replayed.
    no_volume = spec.risk.min_volume_24h is not None
    spec = spec.model_copy(update={"risk": spec.risk.model_copy(update={"min_volume_24h": None})})
    sid = store.create(spec, "backtest", 0)
    store.activate(sid, 1, 0, None)
    engine = Engine(store, lambda q: books.get((q.market.id, q.ts)))
    paused_on = None
    for q in ticks:
        engine.observe(q)
        active = store.strategy(sid).status is StrategyStatus.ACTIVE
        if not active:
            paused_on = paused_on or trading_day(q.ts)
            if trading_day(q.ts) != paused_on:  # assume the user resumes the next day
                store.set_status(sid, StrategyStatus.ACTIVE, q.ts, "new day")
                active, paused_on = True, None
        engine.step(sid, 1, spec, q, entries_on=active)
    return Result(
        games=len({q.market.event_id for q in ticks}),
        quotes=len(ticks),
        trades=list(store.positions(sid)),
        skipped=skipped,
        volume_ignored=no_volume,
        history_limits=history_limits,
        blocked=dict(Counter(reason.value for _, _, reason in engine.blocked)),
    )


def _quotes(r: Replay, spec: StrategySpec, books: dict[tuple[str, int], Book]) -> list[Quote]:
    """The market's life as quotes, ending in its settlement. Adds the book each one would fill against."""
    if (spec.needs_game and r.game is None) or (spec.needs_halftime and r.game and not r.game.has_halftime):
        return []
    blank = replace(r.final, bid=None, ask=None, volume_24h=None, tradable=True, payout=None)
    bars = [b for b in r.bars if b.bid is not None and b.ask is not None]
    if not bars:
        return []
    out = []
    for i, b in enumerate(bars):
        out.append(replace(blank, ts=b.ts, bid=b.bid, ask=b.ask))
        after = bars[i + 1] if i + 1 < len(bars) else None
        if after and after.ts - b.ts <= FILL_WITHIN:
            books[r.final.market.id, b.ts] = _one_level(after.open_bid, after.open_ask)
    if spec.schedule:
        out += _scan_quotes(spec.schedule, out, books)
    if r.game:
        game, before = r.game, last_mid(r.bars, r.game.start - 60) if spec.needs_pregame else None
        out = [replace(q, game=game.at(q.ts), pregame=before if q.ts >= game.start else None) for q in out]
    end = max(r.final.market.closed_at, bars[-1].ts) + 60
    return [*out, replace(r.final, ts=end, bid=None, ask=None, tradable=False)]


def _scan_quotes(s: Schedule, quotes: list[Quote], books: dict[tuple[str, int], Book]) -> list[Quote]:
    """History can skip minutes in which nothing changed, so carry the last quote to the scan time."""
    out = []
    for q, after in pairwise(quotes):
        late = seconds_since_scan(s, q.ts)
        if late is None or not -CARRY <= late < 0 or after.ts <= q.ts - late:
            continue
        at = q.ts - late
        fill = after if after.ts <= at + FILL_WITHIN else q
        books[q.market.id, at] = _one_level(fill.bid, fill.ask)
        out.append(replace(q, ts=at))
    return out


def _one_level(bid: Decimal | None, ask: Decimal | None) -> Book:
    return Book([(bid, DEEP)] if bid else [], [(ask, DEEP)] if ask else [])
