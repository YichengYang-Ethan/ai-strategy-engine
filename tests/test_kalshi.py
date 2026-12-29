import time
from decimal import Decimal as D

import httpx

from strategy_engine.kalshi import Kalshi, quote


def client(handler):
    return httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler))


def test_rate_limit_is_retried(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _: None)
    codes = iter([429, 429, 200])
    k = Kalshi(client(lambda _: httpx.Response(next(codes), json={"ok": 1})))
    assert k.get("/x") == {"ok": 1}


def test_book_turns_no_bids_into_yes_asks():
    body = {
        "orderbook_fp": {
            "yes_dollars": [["0.30", "5"], ["0.33", "7"]],
            "no_dollars": [["0.60", "9"], ["0.65", "4"]],
        }
    }
    b = Kalshi(client(lambda _: httpx.Response(200, json=body))).book("T")
    assert b.bids[0] == (D("0.33"), D(7)) and b.asks[0] == (D("0.35"), D(4))


def test_empty_side_is_not_a_price():
    m = {
        "ticker": "G-LAL",
        "event_ticker": "G",
        "status": "active",
        "yes_bid_dollars": "0.0000",
        "yes_ask_dollars": "1.0000",
    }
    q = quote(m, 0)
    assert q.bid is None and q.ask is None and q.settled_at is None
