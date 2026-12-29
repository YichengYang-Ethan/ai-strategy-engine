"""The worker, the order desk and the Kalshi adapter together, against an exchange held in memory."""

import json
from decimal import Decimal as D

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from support import T0, FakeScores, FakeVenue, make, q

from strategy_engine.adapters.kalshi_orders import DEMO, KalshiOrders
from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.desk import Account
from strategy_engine.application.worker import Worker
from strategy_engine.domain.account import AccountKind, Permit

PEM = Ed25519PrivateKey.generate().private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
)


class MemoryExchange:
    """Fills everything at the asked price, for a 1 cent fee per contract. Can lose its answer."""

    def __init__(self):
        self.orders, self.held, self.lose_answer = [], D(0), False

    def __call__(self, r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            assert r.url.path.endswith("/portfolio/orders")
            return httpx.Response(200, json={"orders": self.orders})
        o = json.loads(r.content)
        assert o["client_order_id"] not in [x["client_order_id"] for x in self.orders]
        n, p = D(o["count"]), D(o["price"])
        buying = o["side"] == "bid"
        self.held += n if buying else -n
        self.orders.append(
            dict(
                client_order_id=o["client_order_id"],
                status="executed",
                fill_count_fp=str(n),
                taker_fill_cost_dollars=str(n * (p if buying else 1 - p)),
                maker_fill_cost_dollars="0",
                taker_fees_dollars=str(n * D("0.01")),
                maker_fees_dollars="0",
            )
        )
        if self.lose_answer:
            return httpx.Response(503)
        return httpx.Response(
            201, json=dict(fill_count=str(n), average_fill_price=str(p), average_fee_paid="0.01")
        )


def play(lose_answer):
    exchange, venue, clock = MemoryExchange(), FakeVenue(q(0.33, 0.34)), [T0]
    exchange.lose_answer = lose_answer
    orders = KalshiOrders(DEMO, "id", PEM, httpx.MockTransport(exchange))
    store = SqliteStore()
    sid = store.create(make(), "x", T0)
    store.activate(sid, 1, T0, None)
    account = Account(AccountKind.DEMO, orders, lambda: Permit(D(100), D(1000), None))
    worker = Worker(store, {venue.venue: venue}, FakeScores(), lambda: clock[0], account)
    for bid, ask in [(0.33, 0.34)] * 5 + [(0.61, 0.62)] * 5:
        venue.quotes = [q(bid, ask)]
        worker.tick()
        clock[0] += 5
    return exchange, store, sid


def test_buy_and_sell_end_with_nothing_held_and_the_same_profit_either_way():
    results = []
    for lose_answer in (False, True):
        exchange, store, sid = play(lose_answer)
        [p] = store.positions(sid)
        assert len(exchange.orders) == 2 and exchange.held == 0
        assert not p.is_open and store.open_tickets() == []
        results.append((p.bought, p.cost, p.proceeds))
    assert results[0] == results[1]
