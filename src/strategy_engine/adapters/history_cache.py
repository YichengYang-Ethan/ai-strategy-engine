"""Keeps the minute history of finished markets on disk. It never changes, and fetching it is slow."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from pathlib import Path

from ..domain.market import Bar, Book, League, Market, Quote, Venue
from ..ports import MarketData

FORMAT = 1  # part of the file name, so a change of format leaves old files unread


class CachedHistory:
    def __init__(self, inner: MarketData, folder: Path):
        self._inner, self._folder = inner, folder / inner.venue.value

    @property
    def venue(self) -> Venue:
        return self._inner.venue

    @property
    def history_limits(self) -> str:
        return self._inner.history_limits

    def open_quotes(self, league: League) -> list[Quote]:
        return self._inner.open_quotes(league)

    def quote(self, league: League, market_id: str) -> Quote:
        return self._inner.quote(league, market_id)

    def book(self, market: Market) -> Book:
        return self._inner.book(market)

    def settled(self, league: League, games: int) -> list[Quote]:
        return self._inner.settled(league, games)

    def history(self, market: Market, start: int, end: int) -> list[Bar]:
        if (start, end) != (market.opened_at, market.closed_at):
            return self._inner.history(market, start, end)  # part of a market that may still be open
        file = self._folder / f"{market.id}.v{FORMAT}.json"
        if file.exists():
            return [_load(row) for row in json.loads(file.read_text())]
        bars = self._inner.history(market, start, end)
        if not bars:
            return bars  # more likely a gap at the source than a market nobody quoted
        self._folder.mkdir(parents=True, exist_ok=True)
        # Written under a name nobody else uses, then renamed. A crash leaves no half file under the real name, and two
        # requests for the same game don't trip over each other.
        part = self._folder / f"{uuid.uuid4().hex}.part"
        part.write_text(json.dumps([_dump(b) for b in bars]))
        part.replace(file)
        return bars


def _dump(b: Bar) -> list[int | str | None]:
    return [b.ts, *(None if x is None else str(x) for x in (b.open_bid, b.open_ask, b.bid, b.ask))]


def _load(row: list[int | str | None]) -> Bar:
    ts, *prices = row
    open_bid, open_ask, bid, ask = (None if x is None else Decimal(x) for x in prices)
    return Bar(int(ts or 0), open_bid, open_ask, bid, ask)
