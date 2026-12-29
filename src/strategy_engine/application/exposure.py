"""What a strategy has at stake: its positions, plus buys the exchange has not answered yet.

Every limit reads its numbers here, so an order on its way counts the same everywhere.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from ..domain.records import Ticket
from ..ports import StrategyStore


class Exposure:
    def __init__(self, store: StrategyStore):
        self._store = store

    def _pending(self, sid: int) -> Sequence[Ticket]:
        return [t for t in self._store.open_tickets() if t.strategy_id == sid and t.side == "buy"]

    def open_count(self, sid: int) -> int:
        return len(self._store.positions(sid, open_only=True)) + len(self._pending(sid))

    def spent_on(self, sid: int, day: str) -> Decimal:
        """An unanswered buy counts at its limit price. It is at most minutes old, so it belongs to today."""
        return self._store.spent_on(sid, day) + sum((t.qty * t.limit for t in self._pending(sid)), Decimal(0))

    def spent_by_all(self, day: str) -> Decimal:
        return sum((self.spent_on(s.id, day) for s in self._store.strategies()), Decimal(0))
