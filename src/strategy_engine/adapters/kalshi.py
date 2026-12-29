"""Kalshi public market data. No login. https://docs.kalshi.com"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import ROUND_CEILING, Decimal
from typing import Any

from ..domain.fees import FeeModel
from ..domain.market import Bar, Book, League, Market, Quote, Venue, as_price
from .http import JsonClient

D = Decimal
BASE = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {League.NBA: "KXNBAGAME", League.NFL: "KXNFLGAME"}
TAKER_RATE = D("0.07")  # times the series' fee_multiplier
FEE_UNIT = D("0.0001")  # direct members' balances are kept to a hundredth of a cent
MAX_PERIODS = 5000  # most candles one request may span
PAGE = 1000

Raw = dict[str, Any]


def _ts(s: str) -> int:
    return int(datetime.fromisoformat(s).timestamp())


def _team(m: Raw) -> str:
    return str(m["ticker"]).rsplit("-", 1)[1]


def _payout(m: Raw) -> Decimal | None:
    """Only `finalized` is final. A `determined` result can still be disputed and amended."""
    if m.get("status") != "finalized":
        return None
    if m.get("result") in ("yes", "no"):
        return D(1) if m["result"] == "yes" else D(0)
    value = m.get("settlement_value_dollars")
    return D(value) if value else None


class Kalshi:
    venue = Venue.KALSHI
    history_limits = ""

    def __init__(self, http: JsonClient | None = None, past: JsonClient | None = None):
        """`past` reads finished games and price history, when that is not the exchange being traded on."""
        # Limits for calls without a login are not published. League-wide backtests run fine at this pace.
        self._http = http or JsonClient(BASE, per_second=6)
        self._past = past or self._http
        self._fees: dict[League, FeeModel] = {}

    def open_quotes(self, league: League) -> list[Quote]:
        return self._quotes(league, self._markets(league, "open", None))

    def settled(self, league: League, games: int) -> list[Quote]:
        # Two contracts a game. The endpoint returns newest first, and a margin covers late settlements.
        raw = self._markets(league, "settled", 2 * games + 40)
        done = [q for q in self._quotes(league, raw) if q.payout is not None]
        done.sort(key=lambda q: q.market.closed_at, reverse=True)
        keep = set(list(dict.fromkeys(q.market.event_id for q in done))[:games])
        return [q for q in done if q.market.event_id in keep]

    def quote(self, league: League, market_id: str) -> Quote:
        m = self._http.get(f"/markets/{market_id}")["market"]
        event = self._http.get("/markets", {"event_ticker": m["event_ticker"]})["markets"]
        return next(q for q in self._quotes(league, event) if q.market.id == market_id)

    def book(self, market: Market) -> Book:
        """Kalshi lists bids only. A NO bid at p is the same thing as a YES ask at 1 - p."""
        b = self._http.get(f"/markets/{market.id}/orderbook")["orderbook_fp"]
        bids = sorted(((D(p), D(s)) for p, s in b.get("yes_dollars") or []), reverse=True)
        asks = sorted((1 - D(p), D(s)) for p, s in b.get("no_dollars") or [])
        return Book(bids, asks)

    def history(self, market: Market, start: int, end: int) -> list[Bar]:
        """Minutes in which nothing changed are missing from Kalshi's answer."""
        out: list[Bar] = []
        path = f"/series/{SERIES[market.league]}/markets/{market.id}/candlesticks"
        span = (MAX_PERIODS - 1) * 60
        for at in range(start, end, span + 60):
            window = {"start_ts": at, "end_ts": min(at + span, end), "period_interval": 1}
            for c in self._past.get(path, window)["candlesticks"]:
                bid, ask = c["yes_bid"], c["yes_ask"]
                out.append(
                    Bar(
                        c["end_period_ts"],
                        as_price(bid["open_dollars"]),
                        as_price(ask["open_dollars"]),
                        as_price(bid["close_dollars"]),
                        as_price(ask["close_dollars"]),
                    )
                )
        return out

    def _markets(self, league: League, status: str, limit: int | None) -> list[Raw]:
        out: list[Raw] = []
        cursor = ""
        while True:
            size = PAGE if limit is None else min(PAGE, limit - len(out))
            query = {"series_ticker": SERIES[league], "status": status, "limit": size, "cursor": cursor}
            page = (self._past if status == "settled" else self._http).get("/markets", query)
            out += page["markets"]
            cursor = page.get("cursor") or ""
            if not cursor or (limit is not None and len(out) >= limit):
                return out

    def _fee(self, league: League) -> FeeModel:
        if league not in self._fees:
            series = self._http.get(f"/series/{SERIES[league]}")["series"]
            rate = TAKER_RATE * D(str(series.get("fee_multiplier", 1)))
            self._fees[league] = FeeModel(rate, FEE_UNIT, ROUND_CEILING)
        return self._fees[league]

    def _quotes(self, league: League, raw: list[Raw]) -> list[Quote]:
        teams: dict[str, set[str]] = defaultdict(set)
        for m in raw:
            teams[m["event_ticker"]].add(_team(m))
        fee, now = self._fee(league), int(datetime.now().timestamp())
        out = []
        for m in raw:
            market = Market(
                venue=self.venue,
                id=m["ticker"],
                event_id=m["event_ticker"],
                league=league,
                team=_team(m),
                team_name=m["yes_sub_title"],
                teams=frozenset(teams[m["event_ticker"]]),
                # KXNFLGAME-27JAN03DENNE is the game on 3 January 2027
                game_day=datetime.strptime(m["event_ticker"].split("-")[1][:7], "%y%b%d").date(),
                fee=fee,
                opened_at=_ts(m["open_time"]),
                closed_at=_ts(m["close_time"]),
            )
            out.append(
                Quote(
                    market=market,
                    ts=now,
                    bid=as_price(m.get("yes_bid_dollars")),
                    ask=as_price(m.get("yes_ask_dollars")),
                    volume_24h=D(m["volume_24h_fp"]) if m.get("volume_24h_fp") else None,
                    tradable=m.get("status") == "active",
                    payout=_payout(m),
                )
            )
        return out
