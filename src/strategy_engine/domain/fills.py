"""Fills worked out from an order book. Buys take asks, sells take bids, and depth runs out."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .fees import FeeModel, Parts
from .market import Book

D = Decimal


@dataclass(frozen=True, slots=True)
class Fill:
    qty: int
    notional: Decimal
    fee: Decimal
    worst: Decimal | None = None  # the last price it had to accept, used as the limit of a real order

    @property
    def avg(self) -> Decimal:
        return self.notional / self.qty


def _fill(parts: Parts, fees: FeeModel) -> Fill:
    return Fill(sum(q for q, _ in parts), _notional(parts), fees.fee(parts), parts[-1][1])


def _notional(parts: Parts) -> Decimal:
    return sum((q * p for q, p in parts), D(0))


def buy(book: Book, budget: Decimal, limit: Decimal, fees: FeeModel, min_order: int = 1) -> Fill | None:
    """Spend at most budget, fee included, at prices no higher than limit."""
    parts: Parts = []

    def affordable(extra: tuple[int, Decimal]) -> bool:
        trial = [*parts, extra]
        return _notional(trial) + fees.fee(trial) <= budget

    for price, size in book.asks:
        if price > limit:
            break
        lo, hi = 0, int(min(size, budget / price))
        while lo < hi:  # largest whole number of contracts that still fits the budget
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if affordable((mid, price)) else (lo, mid - 1)
        if lo:
            parts.append((lo, price))
        if lo < int(size):
            break
    return _fill(parts, fees) if sum(q for q, _ in parts) >= max(min_order, 1) else None


def sell(book: Book, qty: int, fees: FeeModel, floor: Decimal | None = None) -> Fill | None:
    """Sell what the book takes at `floor` or better. Without a floor, at any price somebody bids."""
    parts: Parts = []
    left = qty
    for price, size in book.bids:
        if floor is not None and price < floor:
            break
        if take := min(left, int(size)):
            parts.append((take, price))
            left -= take
        if not left:
            break
    return _fill(parts, fees) if parts else None
