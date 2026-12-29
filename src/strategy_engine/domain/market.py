"""Markets, quotes and order books, in one shape for every venue."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from .fees import FeeModel
from .game import Game

D = Decimal


class Venue(StrEnum):
    KALSHI = "kalshi"
    POLYMARKET = "polymarket"


class League(StrEnum):
    NBA = "NBA"
    NFL = "NFL"


@dataclass(frozen=True, slots=True)
class Market:
    """One contract that pays $1 if `team` wins. Team codes are the same on every venue."""

    venue: Venue
    id: str
    event_id: str
    league: League
    team: str
    team_name: str
    teams: frozenset[str]
    game_day: date  # New York calendar day
    fee: FeeModel
    opened_at: int
    closed_at: int
    min_order: int = 1
    venue_ref: str = ""  # whatever the adapter needs to find it again, opaque to everyone else


@dataclass(frozen=True, slots=True)
class Quote:
    market: Market
    ts: int
    bid: Decimal | None  # None means nobody is bidding. It is never written as zero.
    ask: Decimal | None
    volume_24h: Decimal | None = None  # in the venue's own unit
    tradable: bool = True
    payout: Decimal | None = None  # set only once the venue's result is final
    game: Game | None = None
    pregame: Decimal | None = None  # midpoint a minute before the scheduled start

    @property
    def mid(self) -> Decimal | None:
        return None if self.bid is None or self.ask is None else (self.bid + self.ask) / 2


@dataclass(frozen=True, slots=True)
class Book:
    """(price, size) levels, best price first."""

    bids: list[tuple[Decimal, Decimal]] = field(default_factory=list)
    asks: list[tuple[Decimal, Decimal]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Bar:
    """Two-sided quote over one historical minute. `ts` is the end of the minute."""

    ts: int
    open_bid: Decimal | None
    open_ask: Decimal | None
    bid: Decimal | None
    ask: Decimal | None


def as_price(x: str | float | None) -> Decimal | None:
    """Venues send 0 for an empty bid and 1 for an empty ask. Neither is a price."""
    v = D(str(x)) if x not in (None, "") else D(0)
    return v if 0 < v < 1 else None


def last_mid(bars: list[Bar], at: int) -> Decimal | None:
    """Midpoint of the last two-sided bar at or before a time."""
    for b in reversed(bars):
        if b.ts <= at and b.bid is not None and b.ask is not None:
            return (b.bid + b.ask) / 2
    return None
