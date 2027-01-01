"""What the API sends. Prices and money are numbers here, for display only. Nothing is computed from them."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from decimal import Decimal
from itertools import accumulate

from pydantic import BaseModel

from ...application.backtest import Result
from ...application.board import BoardGame, BoardView
from ...application.drafting import Reply
from ...application.service import AccountStatus, Preview, Round, Service, Status
from ...domain.account import AccountKind
from ...domain.journal import Entry
from ...domain.records import Heartbeat, Mark, Position, StrategyStatus
from ...domain.strategy import StrategySpec
from .. import render

Exits = tuple[Decimal | None, Decimal | None]  # take profit, stop loss


class Row(BaseModel):
    label: str
    text: str


class PositionView(BaseModel):
    market: str
    title: str
    open: bool
    contracts: int
    entry_price: float
    cost: float
    pnl: float | None  # None when an open position has no known bid
    bid: float | None
    bid_at: int | None
    opened_at: int
    closed_at: int | None
    entry_reason: str
    exit_reason: str | None
    take_profit: float | None
    stop_loss: float | None


class Point(BaseModel):
    ts: int
    value: float


class StrategyView(BaseModel):
    id: int
    name: str
    venue: str
    status: StrategyStatus
    reason: str | None
    live_version: int | None
    draft_version: int | None
    realized_today: float
    total_pnl: float | None  # None when an open position can't be valued
    open_positions: int


class SpecView(BaseModel):
    version: int
    name: str
    rows: list[Row]


class EventView(BaseModel):
    ts: int
    kind: str
    detail: str
    markets: list[str]  # the ones a limit held back, when that is what happened


class StrategyDetail(BaseModel):
    summary: StrategyView
    live: SpecView | None
    draft: SpecView | None
    positions: list[PositionView]
    curve: list[Point]  # realized P&L after each closed position
    events: list[EventView]


class ReplyView(BaseModel):
    strategy_id: int | None
    action: str
    message: str
    questions: list[str]
    assumptions: list[str]


class PreviewView(BaseModel):
    markets: list[str]
    sources: list[str]
    holding: int
    would_buy: list[PositionView]
    held_back: list[str]
    needs_live_history: bool


class BacktestView(BaseModel):
    version: int
    games: int
    quotes: int
    trades: list[PositionView]
    winners: int
    pnl: float
    curve: list[Point]
    notes: list[str]
    explanation: str


class AccountView(BaseModel):
    kind: AccountKind
    ready: bool
    problem: str
    cash: float | None
    per_order: float | None
    per_day: float | None
    until: int | None
    spent_today: float
    missing: list[str]


class HoldingView(BaseModel):
    strategy_id: int
    strategy: str
    venue: str
    position: PositionView


class OverviewView(BaseModel):
    now: int
    worker_running: bool
    worker_seen: int | None  # when it last finished a pass
    worker_markets: int
    active: int
    total_pnl: float | None  # None when an open position can't be valued
    realized_today: float
    at_risk: float  # what the open positions cost
    closed: int
    winners: int
    curve: list[Point]
    holdings: list[HoldingView]


class PriceView(BaseModel):
    venue: str
    team: str
    bid: float | None
    ask: float | None


class GameView(BaseModel):
    league: str
    day: str
    start: int | None
    state: str  # pre, live, halftime, off, or unknown when the score feed has no match
    teams: list[str]
    names: list[str]
    scores: list[int | None]
    prices: list[PriceView]


class BoardResponse(BaseModel):
    ts: int
    games: list[GameView]
    missing: list[str]


class WorkerView(BaseModel):
    running: bool


def _num(x: Decimal | None) -> float | None:
    return None if x is None else float(x)


def spec(version: int, s: StrategySpec) -> SpecView:
    return SpecView(
        version=version, name=s.name, rows=[Row(label=a, text=b) for a, b in render.strategy_rows(s)]
    )


def position(
    p: Position, pnl: Decimal | None, mark: Mark | None = None, exits: Exits = (None, None)
) -> PositionView:
    return PositionView(
        market=p.market_id,
        title=render.market(p.market_id),
        open=p.is_open,
        contracts=p.bought,
        entry_price=float(p.entry_price),
        cost=float(p.cost),
        pnl=_num(pnl),
        bid=_num(mark.bid) if mark else None,
        bid_at=mark.ts if mark else None,
        opened_at=p.opened_at,
        closed_at=p.closed_at,
        entry_reason=p.entry_reason,
        exit_reason=p.exit_reason,
        take_profit=_num(exits[0]),
        stop_loss=_num(exits[1]),
    )


def strategy(s: Status) -> StrategyView:
    values = [s.value(p) for p in s.positions]
    known = [v for v in values if v is not None]
    return StrategyView(
        id=s.strategy.id,
        name=s.spec.name,
        venue=s.spec.universe.venue,
        status=s.strategy.status,
        reason=s.strategy.reason,
        live_version=s.strategy.live_version,
        draft_version=s.draft_version,
        realized_today=float(s.realized_today),
        total_pnl=float(sum(known, Decimal(0))) if len(known) == len(values) else None,
        open_positions=sum(p.is_open for p in s.positions),
    )


def curve(positions: Iterable[Position]) -> list[Point]:
    """Running total of realized P&L, one point per closed position."""
    closed = sorted((p for p in positions if p.closed_at), key=lambda p: p.closed_at or 0)
    totals = accumulate(p.pnl for p in closed)
    return [Point(ts=p.closed_at or 0, value=float(t)) for p, t in zip(closed, totals, strict=True)]


def _position(s: Status, p: Position, exits: Exits) -> PositionView:
    return position(p, s.value(p), s.marks.get(p.market_id) if p.is_open else None, exits)


def detail(
    s: Status, draft: SpecView | None, events: list[Entry], exits: Callable[[Position], Exits]
) -> StrategyDetail:
    rows = [_position(s, p, exits(p)) for p in reversed(s.positions)]
    live = s.strategy.live_version
    return StrategyDetail(
        summary=strategy(s),
        live=spec(live, s.spec) if live else None,
        draft=draft,
        positions=rows,
        curve=curve(s.positions),
        events=[
            EventView(
                ts=e.ts,
                kind=e.kind,
                detail=render.readable(e.detail),
                markets=[render.market(m) for m in e.markets],
            )
            for e in reversed(events)
        ],
    )


def show(svc: Service, sid: int) -> StrategyDetail:
    s, latest = svc.status(sid), svc.latest(sid)
    is_draft = s.strategy.live_version is None or s.draft_version is not None
    draft = spec(latest.number, latest.spec) if is_draft else None
    return detail(s, draft, list(svc.events(sid, 50)), svc.exit_prices)


def reply(r: Reply, sid: int | None) -> ReplyView:
    return ReplyView(
        strategy_id=sid,
        action=r.action,
        message=r.message,
        questions=r.questions,
        assumptions=r.assumptions if r.action == "draft" else [],
    )


def preview(p: Preview) -> PreviewView:
    return PreviewView(
        markets=[m.id for m in p.markets],
        sources=list(p.sources),
        holding=p.holding,
        would_buy=[position(x, None) for x in p.would_buy],
        held_back=[f"Held back in {n} market(s): {reason}" for reason, n in p.held_back.items()],
        needs_live_history=p.needs_live_history,
    )


def backtest(r: Round) -> BacktestView:
    x: Result = r.result
    return BacktestView(
        version=r.version,
        games=x.games,
        quotes=x.quotes,
        trades=[position(t, t.pnl) for t in x.trades],
        winners=x.winners,
        pnl=float(x.pnl),
        curve=curve(x.trades),
        notes=render.backtest_notes(x),
        explanation=r.explanation,
    )


def account(a: AccountStatus) -> AccountView:
    return AccountView(
        kind=a.kind,
        ready=a.ready,
        problem=a.problem,
        cash=_num(a.cash),
        per_order=_num(a.permit.per_order) if a.permit else None,
        per_day=_num(a.permit.per_day) if a.permit else None,
        until=a.permit.until if a.permit else None,
        spent_today=float(a.spent_today),
        missing=list(a.missing),
    )


def overview(
    now: int, all_: list[Status], beat: Heartbeat | None, running: bool, exits: Callable[[Position], Exits]
) -> OverviewView:
    every = [(s, p) for s in all_ for p in s.positions]
    held = [(s, p) for s, p in every if p.is_open]
    closed = [p for _, p in every if not p.is_open]
    values = [s.value(p) for s, p in every]
    known = [v for v in values if v is not None]
    return OverviewView(
        now=now,
        worker_running=running,
        worker_seen=beat.ts if beat else None,
        worker_markets=beat.markets if beat else 0,
        active=sum(s.strategy.status is StrategyStatus.ACTIVE for s in all_),
        total_pnl=float(sum(known, Decimal(0))) if len(known) == len(values) else None,
        realized_today=float(sum((s.realized_today for s in all_), Decimal(0))),
        at_risk=float(sum((p.cost for _, p in held), Decimal(0))),
        closed=len(closed),
        winners=sum(p.pnl > 0 for p in closed),
        curve=curve(closed),
        holdings=[
            HoldingView(
                strategy_id=s.strategy.id,
                strategy=s.spec.name,
                venue=p.venue,
                position=_position(s, p, exits(p)),
            )
            for s, p in held
        ],
    )


def _game(g: BoardGame) -> GameView:
    teams = sorted(g.names)
    scores = g.game.scores if g.game else {}
    return GameView(
        league=g.league,
        day=g.market.game_day.isoformat(),
        start=g.game.start if g.game else None,
        state=g.game.state if g.game else "unknown",
        teams=teams,
        names=[g.names[t] for t in teams],
        scores=[scores.get(t) for t in teams],
        prices=[
            PriceView(venue=v, team=t, bid=_num(q.bid), ask=_num(q.ask))
            for (v, t), q in sorted(g.quotes.items())
        ],
    )


def board(b: BoardView) -> BoardResponse:
    return BoardResponse(ts=b.ts, games=[_game(g) for g in b.games], missing=list(b.missing))
