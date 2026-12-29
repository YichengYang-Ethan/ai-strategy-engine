"""Every action a user can take. The command line, a web chat and agent tools all call this class.

It returns data. Turning it into text or HTML is up to the interface.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal

from ..domain.calendar import trading_day
from ..domain.market import League, Quote, Venue
from ..domain.records import Event, Position, Strategy, StrategyStatus, Version
from ..domain.strategy import PriceChange, StrategySpec
from ..ports import Clock, LanguageModel, MarketData, ScoreFeed, StrategyStore
from . import backtest
from .drafting import Reply, Teams, Turn, respond
from .engine import Engine
from .snapshots import Snapshots, select

GAMES_ONE_TEAM, GAMES_LEAGUE = 7, 16  # how many finished games a backtest covers by default


class NotAllowed(ValueError):
    """The user asked for something the strategy's current state does not permit."""


@dataclass(frozen=True, slots=True)
class Preview:
    looked_at: int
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
        reply = respond(self._model, history, current, self._known_teams())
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
        return Preview(len(wanted), store.positions(tmp), moves)

    def backtest(self, sid: int, games: int | None = None) -> backtest.Result:
        spec = self.latest(sid).spec
        venue = self._venues[spec.universe.venue]
        data = backtest.load(
            venue, self._scores, spec, games or (GAMES_ONE_TEAM if spec.universe.team else GAMES_LEAGUE)
        )
        return backtest.run(spec, data, self._scratch(), history_limits=venue.history_limits)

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
        return Status(s, waiting, self._store.positions(sid), self._store.realized_on(sid, today))

    def all_status(self) -> list[Status]:
        return [self.status(s.id) for s in self._store.strategies()]

    def events(self, sid: int) -> Sequence[Event]:
        return self._store.events(sid)
