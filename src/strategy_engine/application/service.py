"""Every action a user can take. The command line, a web chat and agent tools all call this class.

It returns data. Turning it into text or HTML is up to the interface.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal

from ..domain import journal
from ..domain.account import AccountKind, Permit
from ..domain.calendar import trading_day
from ..domain.market import League, Market, Quote, Venue
from ..domain.records import Heartbeat, Mark, Position, Strategy, StrategyStatus, Version
from ..domain.rules import exit_prices
from ..domain.strategy import PriceChange, StrategySpec
from ..ports import Clock, Exchange, LanguageModel, MarketData, ScoreFeed, SourceUnavailable, StrategyStore
from .backtest import Result, load, run
from .desk import PAPER, Account
from .drafting import Reply, Teams, Turn, propose_fix, respond
from .engine import Engine
from .exposure import Exposure
from .snapshots import Snapshots, select

GAMES_ONE_TEAM, GAMES_LEAGUE = 7, 16  # how many finished games a backtest covers by default


MAX_FIXES = 2  # rounds of repair before the result is shown as it is


CHART_BEFORE, CHART_MAX = 1800, 3 * 86400  # seconds of price history around a trade


LOG_DEPTH = 2000  # stored events that are read to fill the log


class NotAllowed(ValueError):
    """The user asked for something the strategy's current state does not permit."""


@dataclass(frozen=True, slots=True)
class Preview:
    markets: Sequence[Market]  # the contracts the strategy matches now
    sources: Sequence[str]
    holding: int  # contracts it has a position in
    would_buy: Sequence[Position]
    held_back: Mapping[str, int]  # limit -> how many markets it stopped
    needs_live_history: bool


@dataclass(frozen=True, slots=True)
class Activation:
    account: AccountKind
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


@dataclass(frozen=True, slots=True)
class AccountStatus:
    kind: AccountKind
    ready: bool  # a new order would be accepted
    problem: str  # what to do when it is not ready
    cash: Decimal | None
    permit: Permit | None
    spent_today: Decimal
    missing: Sequence[str] = ()  # markets where the exchange holds less than our books say


class Service:
    def __init__(
        self,
        store: StrategyStore,
        venues: Mapping[Venue, MarketData],
        scores: ScoreFeed,
        model: LanguageModel,
        clock: Clock,
        scratch: Callable[[], StrategyStore],
        account: Account = PAPER,
    ):
        """`scratch` makes an empty store for runs that must leave no trace."""
        self._store, self._venues, self._scores = store, venues, scores
        self._model, self._clock, self._scratch = model, clock, scratch
        self._account = account
        self._teams: Teams | None = None

    # chat
    def chat(self, history: Sequence[Turn], sid: int | None) -> tuple[Reply, int | None]:
        """Returns the reply and the strategy it is about. A draft is saved but never activated."""
        current = self.latest(sid).spec if sid else None
        state = _state_for_model(self.status(sid), self.events(sid)) if sid else "none"
        reply = respond(self._model, history, current, self._known_teams(), state)
        said, now = "\n".join(text for who, text in history if who == "user"), self._clock()
        if reply.action == "draft" and reply.spec:
            if sid and reply.spec == current:
                return self._unchanged(sid), sid
            if sid:
                self._store.revise(sid, reply.spec, said, now)
            else:
                sid = self._store.create(reply.spec, said, now)
        elif sid and reply.action == "pause":
            self.pause(sid)
        elif sid and reply.action == "resume":
            self.resume(sid)
        return reply, sid

    def _unchanged(self, sid: int) -> Reply:
        """The model wrote the same strategy again, so there is no new version to save, test or approve."""
        s, latest = self.status(sid), self.latest(sid).number
        if s.strategy.live_version == latest:
            text = f"Nothing changed. Version {latest} is {s.strategy.status}."
        else:
            text = f"Nothing changed. Version {latest} is ready and starts when you activate it."
        return Reply(action="status", message=text, questions=[], assumptions=[], spec=None)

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
        """What the latest version would buy at this moment, given what the strategy holds and has done today.

        A scan counts as due and a pause as lifted. It runs on a copy, so nothing is saved.
        """
        spec = self.latest(sid).spec.model_copy(update={"schedule": None})
        venue, now, store = self._venues[spec.universe.venue], self._clock(), self._store.snapshot()
        wanted = select(self._open(spec, now), spec.universe)
        number = store.revise(sid, spec, "preview", now)
        store.activate(sid, number, now, None)
        before = store.positions(sid)
        held = {p.market_id for p in before if p.is_open}
        fresh = [q for q in wanted if q.market.id not in held]
        engine = Engine(store, lambda q: venue.book(q.market))
        for q in fresh:
            engine.step(sid, number, spec, q, entries_on=True)
        bought = store.positions(sid)[len(before) :]
        held_back = Counter(str(reason) for _, _, reason in engine.blocked)
        after = store.strategy(sid)
        if after.status is StrategyStatus.PAUSED:  # today's loss had already reached its limit
            held_back[after.reason or "paused"] = len(fresh)
        store.close()
        moves = any(isinstance(c, PriceChange) for c in spec.entry)
        return Preview([q.market for q in wanted], _sources(spec), len(held), bought, held_back, moves)

    def backtest(self, sid: int, games: int | None = None) -> Result:
        spec = self.latest(sid).spec
        return self._replay(spec, games)(spec)

    def improve(self, sid: int, games: int | None = None) -> list[Round]:
        """Test the draft. If a limit nobody asked for kept it from trading, change that, save a new draft, retest.

        It fixes rules that can't trade. It never looks at profit, because tuning on a few games fits noise.
        """
        rounds: list[Round] = []
        latest = self.latest(sid)
        said = [self._store.version(sid, n).request for n in range(1, latest.number + 1)]
        requests = list(dict.fromkeys(line for text in said for line in text.splitlines() if line))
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
        self._check_account(latest.spec)
        found = select(self._open(latest.spec, now), latest.spec.universe)
        if not found:
            raise NotAllowed("no open market matches this strategy right now")
        one_game = latest.spec.universe.scope == "next_game"
        self._store.activate(sid, latest.number, now, found[0].market.event_id if one_game else None)
        return Activation(self._account.kind, sid, latest.number, len(found))

    def _check_account(self, spec: StrategySpec) -> None:
        """Refuse a strategy that this account could never fill, before it starts."""
        if self._account.kind is AccountKind.PAPER:
            return
        permit = self._account.permit()
        if problem := self._account_problem(permit):
            raise NotAllowed(problem)
        if permit and Decimal(str(spec.position_usd)) > permit.per_order:
            raise NotAllowed(
                f"it buys up to ${spec.position_usd:g} at a time, and this account allows ${permit.per_order}"
            )

    def _account_problem(self, permit: Permit | None) -> str:
        if self._account.kind is AccountKind.PAPER:
            return ""
        if self._account.exchange is None:
            return self._account.problem
        if permit is None:
            return "the account is locked. In a terminal: se --account live unlock --per-order 5 --per-day 20"
        if permit.until is not None and self._clock() >= permit.until:
            return "the permission to trade has run out. Unlock the account again in a terminal"
        return ""

    def account(self) -> AccountStatus:
        permit = self._account.permit()
        problem = self._account_problem(permit)
        cash, missing = None, []
        if self._account.exchange is not None:
            try:
                cash = self._account.exchange.cash()
                missing = self._missing(self._account.exchange)
            except SourceUnavailable as e:
                problem = problem or f"the exchange does not answer: {e}"
        day = trading_day(self._clock())
        spent = Exposure(self._store).spent_by_all(day)
        return AccountStatus(self._account.kind, not problem, problem, cash, permit, spent, missing)

    def _missing(self, exchange: Exchange) -> list[str]:
        """More than we think is fine: the user may trade there as well. Less means our books are wrong."""
        ours: Counter[str] = Counter()
        for s in self._store.strategies():
            for p in self._store.positions(s.id, open_only=True):
                ours[p.market_id] += p.qty
        theirs = exchange.holdings() if ours else {}
        return [m for m, n in ours.items() if theirs.get(m, 0) < n]

    def now(self) -> int:
        return self._clock()

    def heartbeat(self) -> Heartbeat | None:
        """The venue that was checked longest ago decides, so one that hangs can't hide behind the other."""
        beats = self._store.heartbeats().values()
        return Heartbeat(min(b.ts for b in beats), sum(b.markets for b in beats)) if beats else None

    def pause(self, sid: int) -> None:
        """Stops new entries. Positions already open keep their exits."""
        if self._store.strategy(sid).status is not StrategyStatus.ACTIVE:
            raise NotAllowed("only an active strategy can be paused")
        self._store.set_status(sid, StrategyStatus.PAUSED, self._clock(), "paused by user")

    def resume(self, sid: int) -> None:
        if self._store.strategy(sid).status is not StrategyStatus.PAUSED:
            raise NotAllowed("only a paused strategy can be resumed")
        self._check_account(self.status(sid).spec)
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

    def events(self, sid: int, limit: int = 20) -> Sequence[journal.Entry]:
        return journal.read(self._store.events(sid, LOG_DEPTH), limit)

    def exit_prices(self, p: Position) -> tuple[Decimal | None, Decimal | None]:
        """(take profit, stop loss) under the version the position was opened with."""
        return exit_prices(self._store.version(p.strategy_id, p.version).spec.exit, p)

    def chart(self, sid: int, market_id: str, start: int, end: int) -> list[tuple[int, Decimal]]:
        """Midpoints around a trade."""
        u = self.latest(sid).spec.universe
        held = next((p for p in self._store.positions(sid) if p.market_id == market_id), None)
        where, league = (held.venue, held.league) if held else (u.venue, u.league)
        venue = self._venues[where]
        end = min(end + CHART_BEFORE, self._clock())
        start = max(start - CHART_BEFORE, end - CHART_MAX)
        bars = venue.history(venue.quote(league, market_id).market, start, end)
        return [(b.ts, (b.bid + b.ask) / 2) for b in bars if b.bid is not None and b.ask is not None]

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


def _state_for_model(s: Status, events: Sequence[journal.Entry]) -> str:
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
            "last_events": [str(e) for e in events[-10:]],
        }
    )
