"""What the API sends. Prices and money are numbers here, for display only. Nothing is computed from them."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from ...application.backtest import Result
from ...application.service import Preview, Round, Status
from ...domain.records import Event, Position, StrategyStatus
from ...domain.strategy import StrategySpec
from .. import render


class Row(BaseModel):
    label: str
    text: str


class PositionView(BaseModel):
    market: str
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


class StrategyDetail(BaseModel):
    summary: StrategyView
    live: SpecView | None
    draft: SpecView | None
    positions: list[PositionView]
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
    would_buy: list[PositionView]
    needs_live_history: bool


class BacktestView(BaseModel):
    version: int
    games: int
    quotes: int
    trades: list[PositionView]
    winners: int
    pnl: float
    notes: list[str]
    explanation: str


class WorkerView(BaseModel):
    running: bool


def _num(x: Decimal | None) -> float | None:
    return None if x is None else float(x)


def spec(version: int, s: StrategySpec) -> SpecView:
    return SpecView(
        version=version, name=s.name, rows=[Row(label=a, text=b) for a, b in render.strategy_rows(s)]
    )


def position(
    p: Position, pnl: Decimal | None, bid: Decimal | None = None, at: int | None = None
) -> PositionView:
    return PositionView(
        market=p.market_id,
        open=p.is_open,
        contracts=p.bought,
        entry_price=float(p.entry_price),
        cost=float(p.cost),
        pnl=_num(pnl),
        bid=_num(bid),
        bid_at=at,
        opened_at=p.opened_at,
        closed_at=p.closed_at,
        entry_reason=p.entry_reason,
        exit_reason=p.exit_reason,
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


def detail(s: Status, draft: SpecView | None, events: list[Event]) -> StrategyDetail:
    rows = []
    for p in reversed(s.positions):
        mark = s.marks.get(p.market_id) if p.is_open else None
        rows.append(position(p, s.value(p), mark.bid if mark else None, mark.ts if mark else None))
    live = s.strategy.live_version
    return StrategyDetail(
        summary=strategy(s),
        live=spec(live, s.spec) if live else None,
        draft=draft,
        positions=rows,
        events=[EventView(ts=e.ts, kind=e.kind, detail=e.detail) for e in reversed(events)],
    )


def preview(p: Preview) -> PreviewView:
    return PreviewView(
        markets=[m.id for m in p.markets],
        sources=list(p.sources),
        would_buy=[position(x, None) for x in p.would_buy],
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
        notes=render.backtest_notes(x),
        explanation=r.explanation,
    )
