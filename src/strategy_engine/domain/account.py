"""Which money a strategy trades with, and how much of it may be used."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum


class AccountKind(StrEnum):
    PAPER = "paper"  # live prices, fills worked out here
    DEMO = "demo"  # orders go to Kalshi's test exchange, with mock funds
    LIVE = "live"  # orders go to Kalshi, with real money


@dataclass(frozen=True, slots=True)
class Permit:
    """What one account may spend, whatever its strategies ask for. Fees included."""

    per_order: Decimal
    per_day: Decimal
    until: int | None  # None means it does not run out
