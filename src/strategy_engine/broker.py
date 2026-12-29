"""Simulated fills. Buys take asks, sells take bids, and depth runs out."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_CEILING, Decimal

from .scores import Game

D = Decimal
CENT = D("0.01")


@dataclass(frozen=True)
class Quote:
    ticker: str
    event: str
    ts: int
    bid: D | None
    ask: D | None
    volume_24h: D | None = None
    tradable: bool = True
    settled_at: D | None = None  # 1, 0, or a scalar value once the market has a result
    game: Game | None = None
    pregame: D | None = None  # midpoint just before the scheduled start


@dataclass(frozen=True)
class Book:
    """Best price first. asks are YES asks, which come from resting NO bids."""

    bids: list[tuple[D, D]] = field(default_factory=list)
    asks: list[tuple[D, D]] = field(default_factory=list)


@dataclass(frozen=True)
class Fill:
    qty: int
    notional: D
    fee: D

    @property
    def avg(self) -> D:
        return self.notional / self.qty


def taker_fee(parts: list[tuple[int, D]], multiplier: D = D(1)) -> D:
    raw = sum((D("0.07") * multiplier * q * p * (1 - p) for q, p in parts), D(0))
    return raw.quantize(CENT, rounding=ROUND_CEILING)


def buy(book: Book, budget: D, limit: D, multiplier: D = D(1)) -> Fill | None:
    """Spend at most budget, fee included, at prices no higher than limit."""
    parts: list[tuple[int, D]] = []

    def total(ps: list[tuple[int, D]]) -> D:
        return sum((q * p for q, p in ps), D(0)) + taker_fee(ps, multiplier)

    for price, size in book.asks:
        if price > limit:
            break
        lo, hi = 0, int(min(size, budget / price))
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if total([*parts, (mid, price)]) <= budget else (lo, mid - 1)
        if lo:
            parts.append((lo, price))
        if lo < int(size):
            break
    if not parts:
        return None
    return Fill(sum(q for q, _ in parts), sum((q * p for q, p in parts), D(0)), taker_fee(parts, multiplier))


def sell(book: Book, qty: int, multiplier: D = D(1)) -> Fill | None:
    parts: list[tuple[int, D]] = []
    left = qty
    for price, size in book.bids:
        take = min(left, int(size))
        if take:
            parts.append((take, price))
            left -= take
        if not left:
            break
    if not parts:
        return None
    return Fill(qty - left, sum((q * p for q, p in parts), D(0)), taker_fee(parts, multiplier))
