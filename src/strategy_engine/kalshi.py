"""Public Kalshi market data. No login and no order endpoints."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx

from .broker import Book, Quote
from .spec import SERIES, Universe

BASE = "https://api.elections.kalshi.com/trade-api/v2"
D = Decimal


def _ts(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def _price(x: str | None) -> D | None:
    """Kalshi sends 0 for an empty bid and 1 for an empty ask. Neither is a price."""
    v = D(x) if x else D(0)
    return v if 0 < v < 1 else None


class Kalshi:
    def __init__(self, client: httpx.Client | None = None, per_second: float = 6, cache: Path | None = None):
        self.http = client or httpx.Client(base_url=BASE, timeout=10)
        self.cache = cache  # finished markets never change, so their history is kept on disk
        self.gap, self.next_at, self.lock = 1 / per_second, 0.0, threading.Lock()

    def _wait_turn(self) -> None:
        """Space requests out across threads. The public API answers bursts with 429."""
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at)
            self.next_at = at + self.gap
        time.sleep(at - now)

    def get(self, path: str, **params) -> dict:
        for attempt in range(6):
            self._wait_turn()
            r = self.http.get(path, params=params)
            if r.status_code != 429 and r.status_code < 500:
                break
            with self.lock:  # every thread backs off, not only the one that was refused
                self.next_at = max(self.next_at, time.monotonic() + 0.5 * 2**attempt)
        r.raise_for_status()
        return r.json()

    def markets(self, league: str, status: str = "open", limit: int = 1000) -> list[dict]:
        out, cursor = [], ""
        while True:
            d = self.get(
                "/markets", series_ticker=SERIES[league], status=status, limit=min(limit, 1000), cursor=cursor
            )
            out += d["markets"]
            cursor = d.get("cursor") or ""
            if not cursor or len(out) >= limit:
                return out[:limit]

    def market(self, ticker: str) -> dict:
        return self.get(f"/markets/{ticker}")["market"]

    def fee_multiplier(self, league: str) -> D:
        return D(str(self.get(f"/series/{SERIES[league]}")["series"].get("fee_multiplier", 1)))

    def book(self, ticker: str) -> Book:
        b = self.get(f"/markets/{ticker}/orderbook")["orderbook_fp"]
        bids = sorted(((D(p), D(s)) for p, s in b.get("yes_dollars") or []), reverse=True)
        asks = sorted((1 - D(p), D(s)) for p, s in b.get("no_dollars") or [])
        return Book(bids, asks)

    def finished_candles(self, league: str, m: dict) -> list[dict]:
        """Full minute history of a settled market."""
        file = self.cache / f"{m['ticker']}.json" if self.cache else None
        if file and file.exists():
            return json.loads(file.read_text())
        rows = self.candles(league, m["ticker"], _ts(m["open_time"]), _ts(m["close_time"]))
        if file:
            self.cache.mkdir(parents=True, exist_ok=True)
            part = file.with_suffix(".part")
            part.write_text(json.dumps(rows))
            part.replace(file)
        return rows

    def candles(self, league: str, ticker: str, start: int, end: int) -> list[dict]:
        out, step = [], 4000 * 60
        for s in range(start, end, step):
            out += self.get(
                f"/series/{SERIES[league]}/markets/{ticker}/candlesticks",
                start_ts=s,
                end_ts=min(s + step - 60, end),
                period_interval=1,
            )["candlesticks"]
        return out


def code(ticker: str) -> str:
    return ticker.rsplit("-", 1)[1]


def team_of(m: dict) -> str:
    return code(m["ticker"])


def quote(m: dict, now: int) -> Quote:
    result = None
    if m.get("result") in ("yes", "no"):
        result = D(1) if m["result"] == "yes" else D(0)
    elif m.get("result") == "scalar" and m.get("settlement_value_dollars"):
        result = D(m["settlement_value_dollars"])
    return Quote(
        m["ticker"],
        m["event_ticker"],
        now,
        _price(m.get("yes_bid_dollars")),
        _price(m.get("yes_ask_dollars")),
        D(m["volume_24h_fp"]) if m.get("volume_24h_fp") else None,
        m.get("status") in ("open", "active"),
        result,
    )


def teams(markets: list[dict]) -> dict[str, str]:
    return {team_of(m): m["yes_sub_title"] for m in markets}


def select(markets: list[dict], u: Universe, pinned_event: str | None = None) -> list[dict]:
    """Markets a strategy may look at. next_game stays on the game chosen at approval."""
    if pinned_event:
        markets = [m for m in markets if m["event_ticker"] == pinned_event]
    if u.team:
        markets = [m for m in markets if team_of(m) == u.team]
    markets = sorted(markets, key=lambda m: (m["occurrence_datetime"], m["ticker"]))
    if u.scope == "next_game" and not pinned_event and markets:
        first = markets[0]["event_ticker"]
        markets = [m for m in markets if m["event_ticker"] == first]
    return markets
