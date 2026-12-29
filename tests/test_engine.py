import json
from decimal import Decimal as D

import pytest
from pydantic import ValidationError

from strategy_engine import agent
from strategy_engine.broker import Book, Quote, buy, sell, taker_fee
from strategy_engine.engine import Engine
from strategy_engine.spec import StrategySpec
from strategy_engine.store import Store

T0 = 1_798_600_000


def make(**over):
    base = dict(
        name="Lakers dip",
        universe=dict(venue="kalshi", league="NBA", team="LAL", scope="every_game"),
        entry_match="all",
        entry=[dict(type="price_level", op="below", value=0.35)],
        position_usd=100,
        exit=dict(take_profit_price=0.60, stop_loss_price=0.20),
        risk=dict(max_open_positions=1, max_entries_per_market=1, max_spread=0.05, max_slippage=0.02),
    )
    for k, v in over.items():
        base[k] = {**base.get(k, {}), **v} if isinstance(v, dict) else v
    return StrategySpec.model_validate(base)


def q(bid, ask, t=0, ticker="G-LAL", **kw):
    return Quote(ticker, "G", T0 + t, D(str(bid)), D(str(ask)), **kw)


def deep(quote):
    return Book([(quote.bid, D(100_000))], [(quote.ask, D(100_000))])


class Rig:
    def __init__(self, spec, store=None, book=deep):
        self.store, self.spec = store or Store(), spec
        self.sid = self.store.create(spec, "test", T0)
        self.store.activate(self.sid, 1, T0, None)
        self.engine = Engine(self.store, book)

    def feed(self, *quotes):
        for x in quotes:
            self.engine.observe(x)
            on = self.store.strategy(self.sid)["status"] == "active"
            self.engine.step(self.sid, 1, self.spec, x, on)
        return self.store.positions(self.sid)


def test_fee_rounds_up_to_a_cent():
    assert taker_fee([(100, D("0.35"))]) == D("1.60")  # 0.07 * 100 * 0.35 * 0.65 = 1.5925


def test_buy_stays_in_budget_and_walks_the_book():
    book = Book(asks=[(D("0.30"), D(100)), (D("0.32"), D(100)), (D("0.40"), D(1000))])
    fill = buy(book, D(50), D("0.35"))
    assert fill.qty > 100 and fill.notional + fill.fee <= 50
    everything = buy(book, D(1000), D("0.35"))
    assert everything.qty == 200  # the 0.40 level is over the limit


def test_sell_can_fill_in_part():
    assert sell(Book(bids=[(D("0.20"), D(30))]), 100).qty == 30


def test_take_profit_and_stop():
    [p] = Rig(make()).feed(q(0.40, 0.41), q(0.33, 0.34, 60), q(0.61, 0.62, 120))
    assert p["reason"].startswith("take profit") and D(p["proceeds"]) > D(p["cost"])
    [p] = Rig(make()).feed(q(0.33, 0.34), q(0.12, 0.13, 60))
    assert p["reason"].startswith("stop") and p["closed"]


def test_level_itself_does_not_trigger():
    assert not Rig(make()).feed(q(0.34, 0.35))


def test_partial_exit_keeps_the_rest_open():
    books = iter(
        [Book(asks=[(D("0.34"), D(100))]), Book(bids=[(D("0.60"), D(40))]), Book(bids=[(D("0.60"), D(999))])]
    )
    rig = Rig(make(), book=lambda _: next(books))
    [p] = rig.feed(q(0.33, 0.34), q(0.60, 0.61, 60))
    assert p["qty"] == 60 and p["closed"] is None
    [p] = rig.feed(q(0.60, 0.61, 120))
    assert p["qty"] == 0 and p["closed"]


def test_restart_does_not_buy_twice(tmp_path):
    path = str(tmp_path / "s.db")
    rig = Rig(make(), Store(path))
    rig.feed(q(0.33, 0.34))
    again = Engine(Store(path), deep)
    again.observe(q(0.33, 0.34, 60))
    again.step(rig.sid, 1, rig.spec, q(0.33, 0.34, 60), True)
    assert len(Store(path).positions(rig.sid)) == 1


def test_pause_stops_entries_but_not_exits():
    rig = Rig(make(risk=dict(max_open_positions=5)))
    rig.feed(q(0.33, 0.34))
    rig.store.set_status(rig.sid, "paused", T0 + 30, "user")
    ps = rig.feed(q(0.30, 0.31, 60, "H-LAL"), q(0.15, 0.16, 90))
    assert len(ps) == 1 and ps[0]["reason"].startswith("stop")


def test_daily_loss_pauses_the_strategy():
    rig = Rig(make(risk=dict(max_daily_loss_usd=30)))
    rig.feed(q(0.33, 0.34), q(0.15, 0.16, 60), q(0.33, 0.34, 120, "H-LAL"))
    assert rig.store.strategy(rig.sid)["status"] == "paused"
    assert len(rig.store.positions(rig.sid)) == 1


def test_daily_loss_counts_open_positions():
    risk = dict(max_daily_loss_usd=30, max_open_positions=5)
    rig = Rig(make(exit=dict(stop_loss_price=None), risk=risk))
    rig.feed(q(0.33, 0.34), q(0.15, 0.16, 60), q(0.33, 0.34, 60, "H-LAL"))
    assert rig.store.strategy(rig.sid)["status"] == "paused"


def test_daily_exposure_cap():
    rig = Rig(make(risk=dict(max_daily_exposure_usd=150, max_open_positions=5)))
    assert len(rig.feed(q(0.33, 0.34), q(0.33, 0.34, 0, "H-LAL"))) == 1


def test_settlement_closes_the_position():
    rig = Rig(make(exit=dict(take_profit_price=None, stop_loss_price=None)))
    [p] = rig.feed(q(0.33, 0.34), Quote("G-LAL", "G", T0 + 60, None, None, tradable=False, settled_at=D(1)))
    assert D(p["proceeds"]) == p["bought"]


def momentum():
    move = dict(type="price_change", op="up_more_than", points=0.10, window_minutes=5)
    return make(
        entry=[move], exit=dict(take_profit_price=None, stop_loss_price=None, take_profit_points=0.05)
    )


def test_momentum_needs_the_whole_window():
    assert not Rig(momentum()).feed(q(0.40, 0.42), q(0.55, 0.57, 60))
    path = [q(0.40, 0.42, 60 * i) for i in range(5)] + [q(0.53, 0.55, 300)]
    [p] = Rig(momentum()).feed(*path)
    assert D(p["entry_price"]) == D("0.55")


def test_a_data_gap_is_not_momentum():
    assert not Rig(momentum()).feed(q(0.40, 0.42), q(0.55, 0.57, 3000))


@pytest.mark.parametrize(
    "over",
    [
        dict(exit=dict(stop_loss_price=0.70)),
        dict(exit=dict(stop_loss_price=0.36, take_profit_price=0.6)),
        dict(exit=dict(take_profit_price=0.30)),
        dict(risk=dict(max_daily_exposure_usd=50)),
    ],
)
def test_contradictions_are_rejected(over):
    with pytest.raises(ValidationError):
        make(**over)


def reply(**kw):
    base = dict(
        action="draft", message="ok", questions=[], assumptions=[], spec=json.loads(make().model_dump_json())
    )
    return json.dumps({**base, **kw})


def test_agent_gets_its_error_back_and_fixes_it():
    bad = json.loads(make().model_dump_json())
    bad["universe"]["team"] = "LAK"
    answers, prompts = iter([reply(spec=bad), reply()]), []

    def ask(prompt, _):
        prompts.append(prompt)
        return next(answers)

    out = agent.respond([("user", "buy the Lakers")], None, {"NBA": {"LAL": "Los Angeles L"}}, ask)
    assert out.spec.universe.team == "LAL" and "LAK is not a NBA team" in prompts[1]


def test_agent_gives_up_instead_of_guessing():
    with pytest.raises(agent.AgentError):
        agent.respond([("user", "x")], None, {"NBA": {}}, lambda *_: reply())


def test_an_edit_waits_for_activation():
    rig = Rig(make())
    rig.store.revise(rig.sid, make(position_usd=50), "half", T0)
    assert rig.store.strategy(rig.sid)["live_version"] == 1 and rig.store.pending_edit(rig.sid)
