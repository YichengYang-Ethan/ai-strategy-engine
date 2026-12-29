"""Taker fees. Both venues charge rate * contracts * price * (1 - price) and differ in rate and rounding."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

D = Decimal
Parts = list[tuple[int, Decimal]]  # (contracts, price)


@dataclass(frozen=True, slots=True)
class FeeModel:
    rate: Decimal
    unit: Decimal  # smallest step a fee is charged in
    rounding: str  # a decimal.ROUND_* constant

    def fee(self, parts: Parts) -> Decimal:
        raw = sum((self.rate * q * p * (1 - p) for q, p in parts), D(0))
        return raw.quantize(self.unit, rounding=self.rounding)
