"""Orders on an exchange: sent once, looked up when unclear, and never past the account's limits."""

from decimal import Decimal as D

import pytest
from support import T0, FakeScores, FakeVenue, Rig, deep, make, q

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.desk import GIVE_UP, READ_LAG, RETRY, Account, Block, ExchangeDesk
from strategy_engine.application.engine import Engine
from strategy_engine.application.service import NotAllowed, Service
from strategy_engine.application.worker import Worker
from strategy_engine.domain.account import AccountKind, Permit
from strategy_engine.domain.fills import Fill
from strategy_engine.domain.market import Book
from strategy_engine.ports import OrderNotSeen, OrderRejected, OutcomeUnknown


class FakeExchange:
    """Fills every order at its limit, unless `answer` says otherwise."""

    def __init__(self):
        self.sent, self.answer, self.found, self.held = [], None, None, {}

    def _give(self, what, t):
        if isinstance(what, BaseException):
            raise what
        return what if what is None or isinstance(what, Fill) else what(t)

    def send(self, t):
        self.sent.append(t)
        return self._give(self.answer or (lambda t: Fill(t.qty, t.qty * t.limit, D("0.5"))), t)

    def find(self, t):
        return self._give(self.found, t)

    def cash(self):
        return D(500)

    def holdings(self):
        return self.held


class LiveRig(Rig):
    def __init__(self, spec=None, permit=None, **kw):
        super().__init__(spec or make(), **kw)
        self.now, self.exchange = T0, FakeExchange()
        self.permit = permit or Permit(D(100), D(1000), None)
        account = Account(AccountKind.DEMO, self.exchange, lambda: self.permit)
        self.desk = ExchangeDesk(self.store, account, lambda: self.now)
        self.engine = Engine(self.store, kw.get("book", deep), self.desk)

    def feed(self, *quotes):
        for x in quotes:
            self.now = x.ts
            super().feed(x)
        return self.store.positions(self.sid)


def test_the_position_is_what_the_exchange_filled_not_what_was_planned():
    rig = LiveRig()
    rig.exchange.answer = Fill(100, D("33.10"), D("1.50"))
    [p] = rig.feed(q(0.33, 0.34))
    assert (p.qty, p.cost) == (100, D("34.60"))
    assert rig.store.open_tickets() == []


def test_a_real_order_can_not_cost_more_than_the_strategy_or_the_account_allows():
    thin = Book([(D("0.31"), D(10))], [(D("0.32"), D(10)), (D("0.34"), D(1000))])
    for permit, most in ((Permit(D(100), D(1000), None), 100), (Permit(D(20), D(1000), None), 20)):
        rig = LiveRig(book=lambda _: thin, permit=permit)
        rig.feed(q(0.31, 0.32))
        [t] = rig.exchange.sent
        assert t.limit == D("0.34") and most - 6 < t.qty * t.limit <= most


@pytest.mark.parametrize("seen_later", [True, False])
def test_an_unclear_answer_is_looked_up_and_never_sent_again(seen_later):
    rig = LiveRig()
    rig.exchange.answer, rig.exchange.found = OutcomeUnknown("HTTP 503"), OrderNotSeen()
    assert rig.feed(q(0.33, 0.34)) == []
    for t in range(5, GIVE_UP, 5):
        rig.feed(q(0.33, 0.34, t))
    assert len(rig.exchange.sent) == 1 and len(rig.store.open_tickets()) == 1
    if seen_later:
        rig.exchange.found = Fill(100, D(34), D(1))
        [p] = rig.feed(q(0.33, 0.34, GIVE_UP))
        assert p.qty == 100 and len(rig.exchange.sent) == 1
    else:
        rig.feed(q(0.33, 0.34, GIVE_UP + 5))
        assert "never reached" in rig.store.events(rig.sid)[-1].detail
    assert rig.store.open_tickets() == []


def test_a_new_order_is_not_believed_missing_right_away():
    """Kalshi's reads run behind its writes."""
    rig = LiveRig()
    rig.exchange.answer = OutcomeUnknown("timeout")
    rig.feed(q(0.33, 0.34))
    rig.exchange.found = AssertionError("asked too early")
    rig.feed(q(0.33, 0.34, READ_LAG - 1))


def test_a_crash_after_sending_does_not_buy_twice(tmp_path):
    rig = LiveRig(store=SqliteStore(tmp_path / "s.db"))
    rig.exchange.answer = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        rig.feed(q(0.33, 0.34))
    again = SqliteStore(tmp_path / "s.db")
    exchange = FakeExchange()
    exchange.found = Fill(100, D(34), D(1))
    account = Account(AccountKind.DEMO, exchange, lambda: Permit(D(100), D(1000), None))
    venue = FakeVenue(q(0.33, 0.34))
    worker = Worker(again, {venue.venue: venue}, FakeScores(), lambda: T0 + READ_LAG, account)
    worker.tick()
    assert exchange.sent == [] and again.positions(rig.sid)[0].qty == 100


def test_a_paused_strategy_still_settles_its_unanswered_order():
    rig = LiveRig()
    rig.exchange.answer = OutcomeUnknown("timeout")
    rig.feed(q(0.33, 0.34))
    rig.store.set_status(rig.sid, "paused", T0, "by user")
    rig.exchange.found = Fill(100, D(34), D(1))
    venue = FakeVenue(q(0.33, 0.34))
    account = Account(AccountKind.DEMO, rig.exchange, lambda: rig.permit)
    Worker(rig.store, {venue.venue: venue}, FakeScores(), lambda: T0 + READ_LAG, account).tick()
    assert len(rig.store.positions(rig.sid)) == 1


def test_a_refused_order_leaves_no_position_and_is_reported_once():
    rig = LiveRig()
    rig.exchange.answer = OrderRejected("HTTP 400 insufficient_balance")
    assert rig.feed(q(0.33, 0.34), q(0.33, 0.34, 5), q(0.33, 0.34, 10)) == []
    events = [e for e in rig.store.events(rig.sid) if e.kind == "order"]
    assert len(events) == 1 and "insufficient_balance" in events[0].detail
    assert {b for _, _, b in rig.engine.blocked} == {Block.REFUSED}


def test_a_refused_order_is_tried_again_after_a_minute_not_every_five_seconds():
    rig = LiveRig()
    rig.exchange.answer = OrderRejected("HTTP 403 not allowed here")
    rig.feed(*[q(0.33, 0.34, t) for t in range(0, RETRY, 5)])
    assert len(rig.exchange.sent) == 1
    rig.exchange.answer = None
    assert len(rig.feed(q(0.33, 0.34, RETRY))) == 1


def test_a_buy_that_found_too_little_is_not_a_refusal():
    rig = LiveRig()
    rig.exchange.answer = lambda t: None
    rig.feed(q(0.33, 0.34), q(0.33, 0.34, 5))
    assert len(rig.exchange.sent) == 2
    assert {b for _, _, b in rig.engine.blocked} == {Block.NO_FILL}


@pytest.mark.parametrize(
    ("permit", "block"),
    [
        (None, Block.LOCKED),
        (Permit(D(100), D(1000), T0), Block.LOCKED),
        (Permit(D(100), D(50), None), Block.ACCOUNT_LIMIT),
    ],
)
def test_no_order_leaves_without_a_permit(permit, block):
    rig = LiveRig()
    rig.permit = permit
    rig.feed(q(0.33, 0.34))
    assert rig.exchange.sent == [] and [k[2] for k in rig.engine.blocked] == [block]


def test_locking_the_account_stops_buying_but_not_selling():
    rig = LiveRig()
    rig.feed(q(0.33, 0.34))
    rig.permit = None
    [p] = rig.feed(q(0.61, 0.62, 60))
    assert not p.is_open and [t.side for t in rig.exchange.sent] == ["buy", "sell"]


def test_the_daily_limit_counts_every_strategy():
    rig = LiveRig(permit=Permit(D(100), D(150), None))
    rig.feed(q(0.33, 0.34))
    other = rig.store.create(make(), "second", T0)
    rig.store.activate(other, 1, T0, None)
    rig.engine.step(other, 1, make(), q(0.33, 0.34, 5), True)
    assert len(rig.exchange.sent) == 1


def service(account):
    venue = FakeVenue(q(0.33, 0.34))
    svc = Service(SqliteStore(), {venue.venue: venue}, FakeScores(), None, lambda: T0, SqliteStore, account)
    return svc, svc._store.create(make(), "x", T0)


@pytest.mark.parametrize(
    ("account", "why"),
    [
        (Account(AccountKind.LIVE, None, lambda: None, "no key yet"), "no key yet"),
        (Account(AccountKind.LIVE, FakeExchange()), "locked"),
        (Account(AccountKind.LIVE, FakeExchange(), lambda: Permit(D(100), D(100), T0)), "run out"),
        (Account(AccountKind.LIVE, FakeExchange(), lambda: Permit(D(50), D(100), None)), "allows \\$50"),
    ],
)
def test_a_strategy_the_account_can_not_fill_is_refused_at_activation(account, why):
    svc, sid = service(account)
    with pytest.raises(NotAllowed, match=why):
        svc.activate(sid)


def test_a_ready_account_activates_and_reports_its_cash():
    svc, sid = service(Account(AccountKind.LIVE, FakeExchange(), lambda: Permit(D(100), D(100), None)))
    svc.activate(sid)
    a = svc.account()
    assert a.ready and a.cash == 500


def test_a_position_the_exchange_does_not_have_is_reported():
    exchange = FakeExchange()
    svc, sid = service(Account(AccountKind.LIVE, exchange, lambda: Permit(D(100), D(100), None)))
    svc._store.record_entry(sid, 1, q(0.33, 0.34), Fill(100, D(34), D(1)), "x")
    assert svc.account().missing == ["G-LAL"]
    exchange.held = {"G-LAL": D(150)}  # the user holds some of their own
    assert svc.account().missing == []


def test_orders_without_an_answer_count_toward_the_strategys_limits():
    rig = LiveRig(make(universe=dict(team=None), risk=dict(max_open_positions=1, max_daily_exposure_usd=100)))
    rig.exchange.answer = OutcomeUnknown("timeout")
    rig.feed(*[q(0.33, 0.34, market_id=m) for m in ("G-LAL", "H-NYK", "I-DEN")])
    assert len(rig.exchange.sent) == 1
    assert {b for _, _, b in rig.engine.blocked} == {Block.OPEN_POSITIONS}


def test_a_second_process_can_not_send_a_second_order():
    """Both engines saw no position. The database lets only one of them have a ticket."""
    rig = LiveRig()
    rig.exchange.answer = OutcomeUnknown("timeout")
    rig.feed(q(0.33, 0.34))
    plan = Fill(10, D("3.4"), D("0.1"), D("0.34"))
    assert rig.desk.buy(rig.sid, 1, q(0.33, 0.34), plan, D(100), "x") is Block.ALREADY_TRADED
    rig.exchange.found = Fill(10, D("3.4"), D("0.1"))
    rig.feed(q(0.33, 0.34, READ_LAG))
    assert len(rig.store.positions(rig.sid)) == 1
    assert rig.desk.buy(rig.sid, 1, q(0.33, 0.34), plan, D(100), "x") is Block.ALREADY_TRADED
    assert len(rig.exchange.sent) == 1
