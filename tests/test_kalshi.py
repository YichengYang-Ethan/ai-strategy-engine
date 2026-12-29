from decimal import Decimal as D

import httpx
import pytest
from support import fake_http, market

from strategy_engine.adapters.kalshi import MAX_PERIODS, Kalshi
from strategy_engine.domain.market import League


def raw(team, **kw):
    base = {
        "ticker": f"KXNBAGAME-26DEC30LALBOS-{team}",
        "event_ticker": "KXNBAGAME-26DEC30LALBOS",
        "status": "active",
        "yes_sub_title": team,
        "yes_bid_dollars": "0.3300",
        "yes_ask_dollars": "0.3400",
        "volume_24h_fp": "1200.00",
        "open_time": "2026-12-20T15:00:00Z",
        "close_time": "2026-12-31T05:00:00Z",
    }
    return {**base, **kw}


def kalshi(*markets, **bodies):
    def handler(req):
        path = req.url.path
        if path.startswith("/series/") and path.endswith("GAME"):
            return httpx.Response(200, json={"series": {"fee_multiplier": 1}})
        if path == "/markets":
            return httpx.Response(200, json={"markets": markets, "cursor": ""})
        return httpx.Response(200, json=next(v for k, v in bodies.items() if path.endswith(k)))

    return Kalshi(fake_http(handler))


def test_reads_a_market():
    [a, b] = kalshi(raw("LAL"), raw("BOS")).open_quotes(League.NBA)
    assert a.market.team == "LAL" and a.market.teams == {"LAL", "BOS"} == b.market.teams
    assert str(a.market.game_day) == "2026-12-30" and a.mid == D("0.335")


def test_empty_side_is_not_a_price():
    [a] = kalshi(raw("LAL", yes_bid_dollars="0.0000", yes_ask_dollars="1.0000")).open_quotes(League.NBA)
    assert a.bid is None and a.ask is None


@pytest.mark.parametrize(
    ("status", "payout"), [("active", None), ("determined", None), ("disputed", None), ("finalized", D(1))]
)
def test_only_finalized_is_final(status, payout):
    [a] = kalshi(raw("LAL", status=status, result="yes")).open_quotes(League.NBA)
    assert a.payout == payout


def test_book_turns_no_bids_into_yes_asks():
    sides = {
        "yes_dollars": [["0.30", "5"], ["0.33", "7"]],
        "no_dollars": [["0.60", "9"], ["0.65", "4"]],
    }
    b = kalshi(orderbook={"orderbook_fp": sides}).book(market())
    assert b.bids[0] == (D("0.33"), D(7)) and b.asks[0] == (D("0.35"), D(4))


def test_long_history_is_split_into_allowed_requests():
    spans = []

    def handler(req):
        start, end = int(req.url.params["start_ts"]), int(req.url.params["end_ts"])
        spans.append((start, end))
        return httpx.Response(200, json={"candlesticks": []})

    Kalshi(fake_http(handler)).history(market(), 0, 12_000 * 60)
    assert all((end - start) // 60 < MAX_PERIODS for start, end in spans)
    assert [s for s, _ in spans[1:]] == [e + 60 for _, e in spans[:-1]] and spans[-1][1] == 12_000 * 60
