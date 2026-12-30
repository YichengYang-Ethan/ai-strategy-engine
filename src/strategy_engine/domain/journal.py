"""The event log as a person reads it.

A limit can hold back dozens of markets in one pass, and the worker logs each of them. Read one by one they bury the
trades, so entries for the same reason are shown as one line that lists its markets. The stored log stays complete.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .calendar import trading_day
from .fills import Fill
from .records import Event

SKIPPED = "skipped"
NAMED = 3  # markets a line of text names before it only counts


@dataclass(frozen=True, slots=True)
class Entry:
    ts: int  # of the newest event in it
    kind: str
    detail: str
    markets: tuple[str, ...] = ()  # the ones held back, newest first

    def __str__(self) -> str:
        if not self.markets:
            return f"{self.kind}: {self.detail}"
        more = len(self.markets) - NAMED
        names = ", ".join(self.markets[:NAMED]) + (f" and {more} more" if more > 0 else "")
        return f"{self.kind}: {self.detail} ({names})"


def trade(fill: Fill, market_id: str, why: str) -> str:
    cents = f"{fill.avg * 100:.2f}".rstrip("0").rstrip(".")
    return f"{fill.qty} {market_id} at {cents}¢, fee ${fill.fee:.2f}. {why}"


def held_back(market_id: str, reason: str) -> str:
    """How the worker writes down an entry that a limit stopped. `read` takes it apart again."""
    return f"{market_id}: {reason}"


def read(events: Iterable[Event], limit: int) -> list[Entry]:
    """The newest `limit` entries, oldest first.

    Skips are joined when they have the same reason and day, and nothing else happened between them.
    """
    entries: list[Entry] = []
    run: dict[tuple[str, str], int] = {}  # (day, reason) -> its place in entries, since the last other event
    for e in reversed(list(events)):
        market_id, _, reason = e.detail.partition(": ")
        if e.kind != SKIPPED or not reason:
            run = {}
            entries.append(Entry(e.ts, e.kind, e.detail))
            continue
        key = (trading_day(e.ts), reason)
        if key in run:
            old = entries[run[key]]
            markets = tuple(dict.fromkeys((*old.markets, market_id)))
            entries[run[key]] = Entry(old.ts, old.kind, old.detail, markets)
        else:
            run[key] = len(entries)
            entries.append(Entry(e.ts, e.kind, reason, (market_id,)))
    return entries[:limit][::-1]
