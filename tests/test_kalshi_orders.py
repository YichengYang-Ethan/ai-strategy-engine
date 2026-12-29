"""What is sent to Kalshi, and how each kind of answer is read. Nothing here reaches the network."""

import base64
import json
from decimal import Decimal as D

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from strategy_engine.adapters.kalshi_orders import DEMO, KalshiOrders, KeyProblem
from strategy_engine.domain.market import League, Venue
from strategy_engine.domain.records import Ticket
from strategy_engine.ports import OrderNotSeen, OrderRejected, OutcomeUnknown, SourceUnavailable

BUY = Ticket(
    "abc",
    1,
    1,
    Venue.KALSHI,
    League.NBA,
    "KXNBAGAME-27JAN01BOSUTA-UTA",
    "buy",
    10,
    D("0.34"),
    1_798_600_000,
    "why",
)
SELL = Ticket("def", 1, 1, BUY.venue, BUY.league, BUY.market_id, "sell", 10, D("0.38"), 1_798_600_000, "why")
ED = ed25519.Ed25519PrivateKey.generate()


def pem(key):
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def client(handler, key=ED):
    return KalshiOrders(DEMO, "key-id", pem(key), httpx.MockTransport(handler))


def answering(status, body=None):
    return client(lambda _: httpx.Response(status, json=body or {}))


def failing(error):
    def handler(_):
        raise error

    return client(handler)


@pytest.mark.parametrize("key", [ED, rsa.generate_private_key(65537, 2048)])
def test_the_signature_covers_time_method_and_path_without_the_query(key):
    seen = []
    client(lambda r: seen.append(r) or httpx.Response(200, json={"market_positions": []}), key).holdings()
    [r] = seen
    assert "limit=1000" in str(r.url)
    text = f"{r.headers['KALSHI-ACCESS-TIMESTAMP']}GET/trade-api/v2/portfolio/positions".encode()
    signature = base64.b64decode(r.headers["KALSHI-ACCESS-SIGNATURE"])
    if key is ED:
        key.public_key().verify(signature, text)
    else:
        pss = padding.PSS(padding.MGF1(hashes.SHA256()), padding.PSS.DIGEST_LENGTH)
        key.public_key().verify(signature, text, pss, hashes.SHA256())


@pytest.mark.parametrize(
    ("ticket", "side", "price", "force", "reduce"),
    [(BUY, "bid", "0.3400", "fill_or_kill", False), (SELL, "ask", "0.3800", "immediate_or_cancel", True)],
)
def test_the_order_that_is_sent(ticket, side, price, force, reduce):
    seen = []
    answer = {"fill_count": "10.00", "average_fill_price": "0.34", "average_fee_paid": "0.0158"}
    fill = client(lambda r: seen.append(r) or httpx.Response(201, json=answer)).send(ticket)
    body = json.loads(seen[0].content)
    assert seen[0].method == "POST" and seen[0].url.path == "/trade-api/v2/portfolio/events/orders"
    assert (body["side"], body["price"], body["time_in_force"]) == (side, price, force)
    assert body["reduce_only"] is reduce and body["client_order_id"] == ticket.id and body["count"] == "10"
    assert (fill.qty, fill.notional, fill.fee) == (10, D("3.40"), D("0.158"))


def test_accepted_is_not_filled():
    assert answering(201, {"fill_count": "0.00", "remaining_count": "0.00"}).send(BUY) is None


@pytest.mark.parametrize(
    "orders", [answering(503), answering(500), answering(201), failing(httpx.ReadTimeout("slow"))]
)
def test_an_unclear_answer_is_unknown_not_failed(orders):
    with pytest.raises(OutcomeUnknown):
        orders.send(BUY)


@pytest.mark.parametrize(
    "orders",
    [answering(400, {"error": {"code": "invalid_order"}}), answering(401), failing(httpx.ConnectError("no"))],
)
def test_a_clear_refusal_is_a_refusal(orders):
    with pytest.raises(OrderRejected):
        orders.send(BUY)


def test_what_the_demo_exchange_answered_on_2026_12_29():
    def refused(status, code):
        return answering(status, {"error": {"code": code}})

    assert refused(409, "fill_or_kill_insufficient_resting_volume").send(BUY) is None
    with pytest.raises(OutcomeUnknown):
        refused(409, "order_already_exists").send(BUY)
    with pytest.raises(OrderRejected, match="not currently allowed"):
        refused(403, "Trading_is_not_currently_allowed_in").send(BUY)


def order(t, **kw):
    base = dict(
        client_order_id=t.id,
        status="executed",
        fill_count_fp="10.00",
        taker_fill_cost_dollars="3.40",
        maker_fill_cost_dollars="0",
        taker_fees_dollars="0.16",
        maker_fees_dollars="0",
    )
    return {"orders": [{**base, "client_order_id": "someone else"}, {**base, **kw}]}


def test_looking_up_an_order():
    found = answering(200, order(BUY)).find(BUY)
    assert (found.qty, found.notional, found.fee) == (10, D("3.40"), D("0.16"))
    # Kalshi reports the sale of 10 YES at 0.38 as buying 10 NO for 6.20
    assert answering(200, order(SELL, taker_fill_cost_dollars="6.20")).find(SELL).notional == D("3.80")
    assert answering(200, order(BUY, fill_count_fp="0.00", status="canceled")).find(BUY) is None
    with pytest.raises(OrderNotSeen):
        answering(200, {"orders": []}).find(BUY)
    with pytest.raises(SourceUnavailable):
        answering(503).find(BUY)


def test_key_files(tmp_path):
    name, key = tmp_path / "id", tmp_path / "key.pem"
    with pytest.raises(KeyProblem, match="no API key"):
        KalshiOrders.from_files(DEMO, name, key)
    name.write_text("key-id\n")
    key.write_bytes(pem(ED))
    key.chmod(0o644)
    with pytest.raises(KeyProblem, match="chmod 600"):
        KalshiOrders.from_files(DEMO, name, key)
    key.chmod(0o600)
    KalshiOrders.from_files(DEMO, name, key)
    key.write_text("not a key")
    with pytest.raises(KeyProblem, match="not a readable"):
        KalshiOrders.from_files(DEMO, name, key)
