"""Every action a user can take. The command line, a web chat and agent tools all call this class.

It returns data. Turning it into text or HTML is up to the interface.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal

from ..domain.calendar import trading_day
from ..domain.market import League, Market, Quote, Venue
from ..domain.records import Event, Mark, Position, Strategy, StrategyStatus, Version
from ..domain.strategy import PriceChange, StrategySpec
from ..ports import Clock, LanguageModel, MarketData, ScoreFeed, StrategyStore
from .backtest import Result, load, run
from .drafting import Reply, Teams, Turn, propose_fix, respond
from .engine import Engine
from .snapshots import Snapshots, select

GAMES_ONE_TEAM, GAMES_LEAGUE = 7, 16  # how many finished games a backtest covers by default


MAX_FIXES = 2  # rounds of repair before the result is shown as it is


class NotAllowed(ValueError):
    """The user asked for something the strategy's current state does not permit."""


@dataclass(frozen=True, slots=True)
class Preview:
    markets: Sequence[Market]  # the contracts the strategy matches now
    sources: Sequence[str]
    would_buy: Sequence[Position]
    needs_live_history: bool


@dataclass(frozen=True, slots=True)
class Activation:
    strategy_id: int
    version: int
    markets: int


@dataclass(frozen=True, slots=True)
class Status:
    strategy: Strategy
    draft_version: int | None  # a newer version that waits for activation
    positions: Sequence[Position]
    realized_today: Decimal
    spec: StrategySpec  # the live version, or the draft if there is none
    marks: Mapping[str, Mark]

    def value(self, p: Position) -> Decimal | None:
        """P&L if sold at the last bid. None when nobody bids or the worker has not seen a quote yet."""
        if not p.is_open:
            return p.pnl
        mark = self.marks.get(p.market_id)
        return None if mark is None or mark.bid is None else p.pnl + p.qty * mark.bid


@dataclass(frozen=True, slots=True)
class Round:
    """One test of one version, and what was changed because of it."""

    version: int
    result: Result
    explanation: str = ""


class Service:
    def __init__(
        self,
        store: StrategyStore,
        venues: Mapping[Venue, MarketData],
        scores: ScoreFeed,
        model: LanguageModel,
        clock: Clock,
        scratch: Callable[[], StrategyStore],
    ):
        """`scratch` makes an empty store for runs that must leave no trace."""
        self._store, self._venues, self._scores = store, venues, scores
        self._model, self._clock, self._scratch = model, clock, scratch
        self._teams: Teams | None = None

    # chat
    def chat(self, history: Sequence[Turn], sid: int | None) -> tuple[Reply, int | None]:
        """Returns the reply and the strategy it is about. A draft is saved but never activated."""
        current = self.latest(sid).spec if sid else None
        state = _state_for_model(self.status(sid), self.events(sid)) if sid else "none"
        reply = respond(self._model, history, current, self._known_teams(), state)
        said, now = history[-1][1], self._clock()
        if reply.action == "draft" and reply.spec:
            if sid:
                self._store.revise(sid, reply.spec, said, now)
            else:
                sid = self._store.create(reply.spec, said, now)
        elif sid and reply.action == "pause":
            self.pause(sid)
        elif sid and reply.action == "resume":
            self.resume(sid)
        return reply, sid

    def _known_teams(self) -> Teams:
        if self._teams is None:
            pairs = [(v, lg) for v in self._venues for lg in League]
            with ThreadPoolExecutor(len(pairs)) as pool:
                found = list(pool.map(lambda p: self._venues[p[0]].open_quotes(p[1]), pairs))
            teams: dict[Venue, dict[League, dict[str, str]]] = {v: {} for v in self._venues}
            for (v, lg), quotes in zip(pairs, found, strict=True):
                teams[v][lg] = {q.market.team: q.market.team_name for q in quotes}
            self._teams = teams
        return self._teams

    # before activation
    def latest(self, sid: int) -> Version:
        return self._store.version(sid)

    def preview(self, sid: int) -> Preview:
        """What the entry rule would pick at this moment, as if any scan were due now. Saves nothing."""
        spec = self.latest(sid).spec.model_copy(update={"schedule": None})
        venue, now, store = self._venues[spec.universe.venue], self._clock(), self._scratch()
        wanted = select(self._open(spec, now), spec.universe)
        tmp = store.create(spec, "preview", now)
        store.activate(tmp, 1, now, None)
        engine = Engine(store, lambda q: venue.book(q.market))
        for q in wanted:
            engine.step(tmp, 1, spec, q, entries_on=True)
        moves = any(isinstance(c, PriceChange) for c in spec.entry)
        return Preview([q.market for q in wanted], _sources(spec), store.positions(tmp), moves)

    def backtest(self, sid: int, games: int | None = None) -> Result:
        spec = self.latest(sid).spec
        return self._replay(spec, games)(spec)

    def improve(self, sid: int, games: int | None = None) -> list[Round]:
        """Test the draft. If a limit nobody asked for kept it from trading, change that, save a new draft, retest.

        It fixes rules that can't trade. It never looks at profit, because tuning on a few games fits noise.
        """
        rounds: list[Round] = []
        latest = self.latest(sid)
        requests = [self._store.version(sid, n).request for n in range(1, latest.number + 1)]
        spec, replay = latest.spec, self._replay(latest.spec, games)
        while True:
            result = replay(spec)
            if result.trades or not result.blocked or len(rounds) == MAX_FIXES:
                return [*rounds, Round(self.latest(sid).number, result)]
            better, why = propose_fix(self._model, spec, requests, _findings(result))
            rounds.append(Round(self.latest(sid).number, result, why))
            if better == spec:
                return rounds
            self._store.revise(sid, better, f"Adjusted after a test. {why}", self._clock())
            spec = better

    def _replay(self, spec: StrategySpec, games: int | None) -> Callable[[StrategySpec], Result]:
        """Load the history once and return a function that replays it."""
        venue = self._venues[spec.universe.venue]
        count = games or (GAMES_ONE_TEAM if spec.universe.team else GAMES_LEAGUE)
        data = load(venue, self._scores, spec, count)

        def replay(s: StrategySpec) -> Result:
            return run(s, data, self._scratch(), history_limits=venue.history_limits)

        return replay

    def _open(self, spec: StrategySpec, now: int) -> list[Quote]:
        u = spec.universe
        return Snapshots(self._venues[u.venue], self._scores).take(u.league, [spec], (), now)

    # running
    def activate(self, sid: int) -> Activation:
        latest, now = self.latest(sid), self._clock()
        found = select(self._open(latest.spec, now), latest.spec.universe)
        if not found:
            raise NotAllowed("no open market matches this strategy right now")
        one_game = latest.spec.universe.scope == "next_game"
        self._store.activate(sid, latest.number, now, found[0].market.event_id if one_game else None)
        return Activation(sid, latest.number, len(found))

    def pause(self, sid: int) -> None:
        """Stops new entries. Positions already open keep their exits."""
        if self._store.strategy(sid).status is not StrategyStatus.ACTIVE:
            raise NotAllowed("only an active strategy can be paused")
        self._store.set_status(sid, StrategyStatus.PAUSED, self._clock(), "paused by user")

    def resume(self, sid: int) -> None:
        if self._store.strategy(sid).status is not StrategyStatus.PAUSED:
            raise NotAllowed("only a paused strategy can be resumed")
        self._store.set_status(sid, StrategyStatus.ACTIVE, self._clock(), "resumed by user")

    def status(self, sid: int) -> Status:
        s, latest = self._store.strategy(sid), self.latest(sid).number
        waiting = latest if s.live_version and latest != s.live_version else None
        today = trading_day(self._clock())
        return Status(
            strategy=s,
            draft_version=waiting,
            positions=self._store.positions(sid),
            realized_today=self._store.realized_on(sid, today),
            spec=self._store.version(sid, s.live_version).spec,
            marks=self._store.marks(),
        )

    def all_status(self) -> list[Status]:
        return [self.status(s.id) for s in self._store.strategies()]

    def events(self, sid: int, limit: int = 20) -> Sequence[Event]:
        return self._store.events(sid, limit)

    def close(self) -> None:
        self._store.close()


def _findings(r: Result) -> str:
    stopped = ", ".join(f"{reason} in {n} market(s)" for reason, n in r.blocked.items())
    return f"{r.games} finished games, no trades. The entry rule came true, but: {stopped}."


def _sources(spec: StrategySpec) -> list[str]:
    venue = spec.universe.venue.title()
    out = [f"{venue}: open markets, quotes and order books", f"{venue}: price history for the backtest"]
    if spec.risk.min_volume_24h:
        out.append(f"{venue}: 24h volume")
    if spec.needs_pregame:
        out.append(f"{venue}: the price a minute before the start")
    if spec.needs_game:
        out.append("ESPN: start times" + (" and halftime scores" if spec.needs_halftime else ""))
    return out


def _state_for_model(s: Status, events: Sequence[Event]) -> str:
    """The facts the model may quote when the user asks how a strategy is doing."""

    def money(x: Decimal | None) -> str:
        return "not known" if x is None else f"{x:+.2f}"

    positions = [
        {
            "market": p.market_id,
            "contracts": p.bought,
            "entry_price": f"{p.entry_price:.2f}",
            "cost": f"{p.cost:.2f}",
            "open": p.is_open,
            "pnl": money(s.value(p)),
            "entered_because": p.entry_reason,
            "exited_because": p.exit_reason,
        }
        for p in s.positions[-20:]
    ]
    values = [s.value(p) for p in s.positions]
    total = None if None in values else sum((v for v in values if v is not None), Decimal(0))
    return json.dumps(
        {
            "status": s.strategy.status,
            "reason": s.strategy.reason,
            "approved_version": s.strategy.live_version,
            "draft_waiting": s.draft_version,
            "realized_today": money(s.realized_today),
            "total_pnl": money(total),
            "trades": len(s.positions),
            "last_positions": positions,
            "last_events": [f"{e.kind}: {e.detail}" for e in events[-10:]],
        }
    )
