import json
from decimal import Decimal as D

import httpx
import pytest
from support import fake_http, market

from strategy_engine.adapters.polymarket import Polymarket
from strategy_engine.domain.market import League


def raw(**kw):
    base = {
        "slug": "nfl-la-jax-2027-01-01",
        "version": "v2",
        "positionIds": ["111", "222"],
        "outcomes": json.dumps(["Rams", "Jaguars"]),
        "outcomePrices": json.dumps(["0.245", "0.755"]),
        "bestBid": 0.24,
        "bestAsk": 0.25,
        "volume24hr": 5000.5,
        "feesEnabled": True,
        "feeSchedule": {"rate": 0.05},
        "orderMinSize": 5,
        "startDate": "2026-12-20T15:00:00Z",
        "gameStartTime": "2027-01-01T01:15:00Z",
        "acceptingOrders": True,
        "closed": False,
        "events": [{"eventDate": "2026-12-31"}],
    }
    return {**base, **kw}


def answer(body):
    return fake_http(lambda _: httpx.Response(200, json=body))


def test_one_market_becomes_two_contracts():
    [la, jac] = Polymarket(gamma=answer([raw()])).open_quotes(League.NFL)
    assert (la.market.team, la.bid, la.ask, la.market.venue_ref) == ("LAR", D("0.24"), D("0.25"), "111")
    assert (jac.market.team, jac.bid, jac.ask, jac.market.venue_ref) == ("JAC", D("0.75"), D("0.76"), "222")
    assert str(la.market.game_day) == "2026-12-31"  # New York day, the slug has the UTC one
    assert la.market.min_order == 5


def test_markets_that_are_not_one_game_are_left_out():
    assert not Polymarket(gamma=answer([raw(slug="nfl-season-series-la-sf")])).open_quotes(League.NFL)


@pytest.mark.parametrize(
    ("fields", "payout"),
    [
        (dict(closed=True), None),
        (dict(closed=True, automaticallyResolved=True), D(1)),
        (dict(closed=True, umaResolutionStatus="resolved"), D(1)),
        (dict(closed=True, umaResolutionStatus="proposed"), None),
    ],
    ids=["closed only", "automatic", "uma", "still proposed"],
)
def test_closed_is_not_resolved(fields, payout):
    p = Polymarket(gamma=answer([raw(outcomePrices=json.dumps(["1", "0"]), **fields)]))
    assert p.open_quotes(League.NFL)[0].payout == payout


def test_a_tie_can_pay_a_fraction():
    tie = raw(closed=True, automaticallyResolved=True, outcomePrices=json.dumps(["0.5", "0.5"]))
    assert [x.payout for x in Polymarket(gamma=answer([tie])).open_quotes(League.NFL)] == [D("0.5")] * 2


def test_book_is_sorted_best_first():
    body = {
        "bids": [{"price": "0.10", "size": "5"}, {"price": "0.24", "size": "7.5"}],
        "asks": [{"price": "0.90", "size": "5"}, {"price": "0.25", "size": "4"}],
    }
    b = Polymarket(clob=answer(body)).book(market())
    assert b.bids[0] == (D("0.24"), D("7.5")) and b.asks[0] == (D("0.25"), D(4))


def prices(by_bucket):
    """Answers with the rows of the requested bucket size that fall inside the requested window."""

    def handler(req):
        p = {k: int(v) for k, v in req.url.params.items() if k in ("start", "end", "bucket_seconds")}
        rows = [r for r in by_bucket.get(p["bucket_seconds"], []) if p["start"] <= r[0] <= p["end"]]
        return httpx.Response(200, json={"data": [{"timestamp": t, "price": x} for t, x in rows]})

    return Polymarket(data=fake_http(handler))


def test_history_assumes_a_spread():
    first, last = prices({60: [(60, 0.245), (120, 0.999)]}).history(market(), 0, 200)
    assert (first.bid, first.ask) == (D("0.24"), D("0.25"))
    assert (last.bid, last.ask) == (D("0.99"), None)  # nobody sells at a dollar


def test_history_follows_pages():
    pages = {
        None: {"data": [{"timestamp": 60, "price": 0.245}], "pagination": {"next_cursor": "b"}},
        "b": {"data": [{"timestamp": 120, "price": 0.255}], "pagination": {"next_cursor": None}},
    }
    data = fake_http(lambda r: httpx.Response(200, json=pages[r.url.params.get("cursor")]))
    assert [b.ts for b in Polymarket(data=data).history(market(), 0, 200)] == [60, 120]


def test_older_history_falls_back_to_five_minutes():
    p = prices({60: [(6000, 0.4), (6060, 0.4)], 300: [(t, 0.4) for t in range(0, 9000, 300)]})
    ts = [b.ts for b in p.history(market(), 0, 6060)]
    assert ts == [*range(0, 6000, 300), 6000, 6060]


@pytest.mark.parametrize("empty_side", [0.39, 0.895])
def test_book_cleared_at_the_start_is_not_a_price(empty_side):
    rows = [(60, 0.785), (120, empty_side), (180, 0.785)]
    assert [b.ts for b in prices({60: rows}).history(market(), 60, 200)] == [60, 180]


def test_a_move_that_stays_is_kept():
    rows = [(60, 0.785), (120, 0.39), (180, 0.40)]
    assert len(prices({60: rows}).history(market(), 60, 200)) == 3


def test_placeholder_before_the_first_quote_is_dropped():
    rows = [(60, 0.5), (120, 0.495), (180, 0.785), (240, 0.5)]
    assert [b.ts for b in prices({60: rows}).history(market(), 60, 300)] == [180, 240]
