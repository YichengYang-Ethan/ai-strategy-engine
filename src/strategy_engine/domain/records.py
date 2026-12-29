"""Stored facts about strategies and positions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from .strategy import StrategySpec

D = Decimal


class StrategyStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"


@dataclass(frozen=True, slots=True)
class Strategy:
    id: int
    status: StrategyStatus
    live_version: int | None
    pinned_event: str | None  # the one game a next_game strategy was activated on
    reason: str | None


@dataclass(frozen=True, slots=True)
class Version:
    strategy_id: int
    number: int
    spec: StrategySpec
    request: str
    created_at: int
    activated_at: int | None


@dataclass(frozen=True, slots=True)
class Position:
    id: int
    strategy_id: int
    version: int
    market_id: str
    event_id: str
    qty: int  # still held
    bought: int
    cost: Decimal
    entry_price: Decimal
    proceeds: Decimal
    opened_at: int
    closed_at: int | None
    entry_reason: str
    exit_reason: str | None

    @property
    def is_open(self) -> bool:
        return self.closed_at is None

    @property
    def pnl(self) -> Decimal:
        """Cash back minus cash in. For an open position this leaves out what is still held."""
        return self.proceeds - self.cost


@dataclass(frozen=True, slots=True)
class Mark:
    """The last quote the worker saw for a market somebody holds."""

    market_id: str
    ts: int
    bid: Decimal | None


@dataclass(frozen=True, slots=True)
class Event:
    ts: int
    kind: str
    detail: str
