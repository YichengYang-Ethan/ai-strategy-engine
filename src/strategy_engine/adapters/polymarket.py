"""Polymarket public market data. No login or wallet. https://docs.polymarket.com"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

from ..domain.fees import FeeModel
from ..domain.market import Bar, Book, League, Market, Quote, Venue, as_price
from ..ports import SourceUnavailable
from .http import JsonClient

D = Decimal
GAMMA = "https://gamma-api.polymarket.com"  # markets
CLOB = "https://clob.polymarket.com"  # order books
DATA = "https://data-api.polymarket.com"  # price history
TAG = {League.NBA: 745, League.NFL: 450}  # from Gamma's /sports
# Polymarket code -> the code used everywhere else, where they differ.
ALIAS = {League.NBA: {}, League.NFL: {"LA": "LAR", "JAX": "JAC"}}
# The NFL tag also holds season-series markets, so only slugs that name one game count.
GAME_SLUG = re.compile(r"^(nba|nfl)-([a-z0-9]+)-([a-z0-9]+)-\d{4}-\d{2}-\d{2}$")
PAGE = 100  # Gamma returns at most this many, whatever limit is asked for
MAX_SPAN = 15 * 86400  # longest window for one history request
FEE_UNIT = D("0.00001")
HALF_SPREAD = D("0.005")
CENT = D("0.01")

Raw = dict[str, Any]


def _ts(s: str) -> int:
    return int(datetime.fromisoformat(s).timestamp())


def _payouts(m: Raw) -> list[Decimal] | None:
    """Closed is not the same as resolved. Duplicate listings get closed with live prices still on them."""
    if not m.get("closed"):
        return None
    if not m.get("automaticallyResolved") and m.get("umaResolutionStatus") != "resolved":
        return None
    return [D(p) for p in json.loads(m["outcomePrices"])]


def _around(price: Decimal | None) -> tuple[Decimal | None, Decimal | None]:
    """History is one price, so assume half a cent either side, widened to whole cents."""
    if price is None:
        return None, None
    bid = (price - HALF_SPREAD).quantize(CENT, ROUND_FLOOR)
    ask = (price + HALF_SPREAD).quantize(CENT, ROUND_CEILING)
    return as_price(str(bid)), as_price(str(ask))


def _without_empty_books(points: list[tuple[int, Decimal]]) -> list[tuple[int, Decimal]]:
    """Drop minutes in which one side of the book was empty.

    Polymarket clears the book when a game starts (clearBookOnStart). Its midpoint then counts the missing side
    as 0 or 1, so 0.78 shows up as 0.39 or 0.89 for a minute and jumps back. That is not a price move. Neither is
    the 0.50 a new market shows until somebody quotes it.
    """
    first = next((i for i, (_, p) in enumerate(points) if abs(p - D("0.5")) > CENT), 0)
    points, out = points[first:], []
    for i, (ts, price) in enumerate(points):
        if 0 < i < len(points) - 1:
            before, after = points[i - 1][1], points[i + 1][1]
            one_sided = min(abs(price - before / 2), abs(price - (before + 1) / 2)) <= 2 * CENT
            if one_sided and abs(after - before) <= 3 * CENT < abs(price - before):
                continue
        out.append((ts, price))
    return out


class Polymarket:
    venue = Venue.POLYMARKET
    history_limits = (
        "Polymarket's history is a midpoint, every minute for about the last week and every five minutes before "
        "that. Half a cent was assumed on either side, and a short dip can be missed. A jump may be a thin book "
        "and not a trade, so results for price-change rules are not reliable here."
    )

    def __init__(
        self, gamma: JsonClient | None = None, clob: JsonClient | None = None, data: JsonClient | None = None
    ):
        # Published limits are 400, 150 and 20 a second. These stay well under them.
        self._gamma = gamma or JsonClient(GAMMA, per_second=10)
        self._clob = clob or JsonClient(CLOB, per_second=10)
        self._data = data or JsonClient(DATA, per_second=10)

    def open_quotes(self, league: League) -> list[Quote]:
        out, offset = [], 0
        while True:
            page = self._page(league, closed=False, offset=offset)
            out += [q for m in page for q in self._quotes(league, m)]
            offset += len(page)
            if len(page) < PAGE:
                return out

    def settled(self, league: League, games: int) -> list[Quote]:
        out: list[Quote] = []
        offset = 0
        while len(out) < 2 * games:
            page = self._page(league, closed=True, offset=offset)
            out += [q for m in page for q in self._quotes(league, m) if q.payout is not None]
            offset += len(page)
            if len(page) < PAGE:
                break
        return out[: 2 * games]

    def quote(self, league: League, market_id: str) -> Quote:
        slug = market_id.split("#")[0]
        for closed in ("false", "true"):  # one query never returns both
            for m in self._gamma.get("/markets", {"slug": slug, "closed": closed}):
                for q in self._quotes(league, m):
                    if q.market.id == market_id:
                        return q
        raise SourceUnavailable(f"Polymarket no longer lists {market_id}")

    def book(self, market: Market) -> Book:
        b = self._clob.get("/book", {"token_id": market.venue_ref})
        levels = {side: [(D(x["price"]), D(x["size"])) for x in b[side]] for side in ("bids", "asks")}
        return Book(sorted(levels["bids"], reverse=True), sorted(levels["asks"]))

    def history(self, market: Market, start: int, end: int) -> list[Bar]:
        """One-minute prices where they are still kept, five-minute ones before that."""
        rows = self._prices(market, max(start, end - MAX_SPAN), end, 60)
        edge = int(rows[0]["timestamp"]) if rows else end
        older: list[Raw] = []
        for at in range(start, edge - 300, MAX_SPAN):
            older += self._prices(market, at, min(at + MAX_SPAN, edge - 1), 300)
        out = []
        for ts, price in _without_empty_books(
            [(int(r["timestamp"]), D(str(r["price"]))) for r in older + rows]
        ):
            bid, ask = _around(as_price(str(price)))
            out.append(Bar(ts, bid, ask, bid, ask))
        return out

    def _prices(self, market: Market, start: int, end: int, seconds: int) -> list[Raw]:
        window: Raw = {"token_id": market.venue_ref, "start": start, "end": end, "bucket_seconds": seconds}
        rows: list[Raw] = []
        while True:
            page = self._data.get("/v2/prices-history", window)
            rows += page["data"]
            cursor = (page.get("pagination") or {}).get("next_cursor")
            if not cursor:
                return rows
            window = {**window, "cursor": cursor}

    def _page(self, league: League, *, closed: bool, offset: int) -> list[Raw]:
        query: Raw = {"tag_id": TAG[league], "sports_market_types": "moneyline", "limit": PAGE}
        query |= {"closed": str(closed).lower(), "offset": offset}
        if closed:
            query |= {"order": "closedTime", "ascending": "false"}
        page: list[Raw] = self._gamma.get("/markets", query)
        return page

    def _quotes(self, league: League, m: Raw) -> list[Quote]:
        """A game is one market with two outcomes. Each outcome becomes its own contract."""
        slug = GAME_SLUG.match(m["slug"])
        if not slug or not m.get("events"):
            return []
        event = m["events"][0]
        codes = [ALIAS[league].get(c.upper(), c.upper()) for c in slug.groups()[1:]]
        refs = m["positionIds"] if m.get("version") == "v2" else json.loads(m["clobTokenIds"])
        payouts, now = _payouts(m), int(datetime.now().timestamp())
        bid, ask = as_price(m.get("bestBid")), as_price(m.get("bestAsk"))
        sides = [(bid, ask), (1 - ask if ask else None, 1 - bid if bid else None)]
        rate = D(str((m.get("feeSchedule") or {}).get("rate", 0))) if m.get("feesEnabled") else D(0)
        out = []
        for i, name in enumerate(json.loads(m["outcomes"])):
            market = Market(
                venue=self.venue,
                id=f"{m['slug']}#{codes[i]}",
                event_id=m["slug"],
                league=league,
                team=codes[i],
                team_name=name,
                teams=frozenset(codes),
                # NFL slugs use the UTC date, eventDate is the New York one
                game_day=date.fromisoformat(event["eventDate"]),
                fee=FeeModel(rate, FEE_UNIT, ROUND_HALF_UP),
                opened_at=_ts(m["startDate"]),
                closed_at=_ts(m.get("closedTime") or m["gameStartTime"]),
                min_order=int(m.get("orderMinSize") or 1),
                venue_ref=refs[i],
            )
            out.append(
                Quote(
                    market=market,
                    ts=now,
                    bid=sides[i][0],
                    ask=sides[i][1],
                    volume_24h=D(str(m["volume24hr"])) if m.get("volume24hr") is not None else None,
                    tradable=bool(m.get("acceptingOrders")) and not m.get("closed"),
                    payout=payouts[i] if payouts else None,
                )
            )
        return out
