import json
from decimal import Decimal as D

import pytest
from support import T0, FakeScores, FakeVenue, make, q
from test_drafting import Scripted, reply

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.service import NotAllowed, Service
from strategy_engine.domain import journal
from strategy_engine.domain.fills import Fill
from strategy_engine.domain.market import Bar
from strategy_engine.domain.records import Mark


def service(venue, *answers):
    return Service(
        SqliteStore(), {venue.venue: venue}, FakeScores(), Scripted(*answers), lambda: T0, SqliteStore
    )


def test_chat_drafts_and_only_activate_starts_it():
    svc = service(FakeVenue(q(0.33, 0.34)), reply())
    _, sid = svc.chat([("user", "buy the Lakers")], None)
    assert svc.status(sid).strategy.status == "draft"
    assert svc.activate(sid).markets == 1 and svc.status(sid).strategy.status == "active"


def test_an_edit_waits_for_activation():
    half = json.loads(make(position_usd=50).model_dump_json())
    svc = service(FakeVenue(q(0.33, 0.34)), reply(), reply(spec=half))
    _, sid = svc.chat([("user", "buy the Lakers")], None)
    svc.activate(sid)
    svc.chat([("user", "half the size")], sid)
    s = svc.status(sid)
    assert s.strategy.live_version == 1 and s.draft_version == 2


def test_agreeing_with_a_draft_does_not_make_another_version():
    svc = service(FakeVenue(q(0.33, 0.34)), reply(), reply(), reply())
    _, sid = svc.chat([("user", "buy the Lakers")], None)
    answer, same = svc.chat([("user", "yes")], sid)
    assert same == sid and svc.latest(sid).number == 1
    assert answer.action == "status" and "Version 1 is ready" in answer.message
    svc.activate(sid)
    answer, _ = svc.chat([("user", "yes")], sid)
    assert svc.latest(sid).number == 1 and "Version 1 is active" in answer.message


def test_preview_leaves_no_trace():
    svc = service(FakeVenue(q(0.33, 0.34)), reply())
    _, sid = svc.chat([("user", "buy the Lakers")], None)
    assert len(svc.preview(sid).would_buy) == 1
    assert not svc.status(sid).positions


def test_what_the_state_does_not_allow_is_refused():
    svc = service(FakeVenue(), reply())
    sid = svc._store.create(make(), "test", T0)
    for action in (svc.activate, svc.pause, svc.resume):
        with pytest.raises(NotAllowed):
            action(sid)


def fix(**kw):
    base = dict(max_spread=None, max_slippage=None, max_open_positions=None, explanation="why")
    return json.dumps({**base, **kw})


def wide_market():
    """One finished game in which the Lakers got cheap while the spread was six cents."""
    venue = FakeVenue()
    venue.listed_elsewhere = [q(None, None, tradable=False, payout=D(1))]
    bid, ask = D("0.28"), D("0.34")
    venue.bars = {"G-LAL": [Bar(T0 + 60 * i, bid, ask, bid, ask) for i in range(3)]}
    return venue


def test_a_draft_that_cannot_trade_is_repaired_and_waits_for_approval():
    svc = service(wide_market(), fix(max_spread=0.06))
    sid = svc._store.create(make(), "buy the Lakers", T0)
    first, second = svc.improve(sid)
    assert first.result.blocked == {"spread too wide": 1} and first.explanation == "why"
    assert len(second.result.trades) == 1 and second.version == 2
    assert svc.status(sid).strategy.status == "draft"


def test_repair_stops_when_the_limit_was_the_users():
    svc = service(wide_market(), fix())
    sid = svc._store.create(make(), "only if the spread is under 5 cents", T0)
    [only] = svc.improve(sid)
    assert svc.latest(sid).number == only.version == 1


def test_repair_gives_up_after_two_changes():
    svc = service(wide_market(), fix(max_spread=0.051), fix(max_spread=0.052))
    sid = svc._store.create(make(), "buy the Lakers", T0)
    assert [r.version for r in svc.improve(sid)] == [1, 2, 3]


def test_losing_money_is_not_repaired():
    venue = wide_market()
    venue.listed_elsewhere = [q(None, None, tradable=False, payout=D(0))]
    svc = service(venue)  # a call to the model would fail, it has no answers
    sid = svc._store.create(make(risk=dict(max_spread=0.10)), "buy the Lakers", T0)
    [only] = svc.improve(sid)
    assert only.result.pnl < 0


def test_open_positions_are_valued_at_the_last_bid():
    svc = service(FakeVenue(q(0.33, 0.34)), reply())
    sid = svc._store.create(make(), "test", T0)
    svc._store.record_entry(sid, 1, q(0.33, 0.34), Fill(100, D(34), D(1)), "test")
    [p] = svc.status(sid).positions
    assert svc.status(sid).value(p) is None
    svc._store.save_marks([Mark("G-LAL", T0, D("0.40"))])
    assert svc.status(sid).value(p) == D(5)


def test_held_back_markets_do_not_push_the_trades_out_of_the_log():
    svc = service(FakeVenue(q(0.33, 0.34)), reply(action="status", spec=None))
    sid = svc._store.create(make(), "test", T0)
    svc._store.log(sid, T0, "bought", "10 G-LAL")
    for i in range(130):
        svc._store.log(sid, T0, journal.SKIPPED, journal.held_back(f"G-{i}", "too many open positions"))
    bought, skipped = svc.events(sid)
    assert bought.kind == "bought" and len(skipped.markets) == 130
    svc.chat([("user", "why did it buy?")], sid)
    assert "bought: 10 G-LAL" in svc._model.prompts[0]


def test_the_model_sees_real_results_when_asked_about_them():
    svc = service(FakeVenue(q(0.33, 0.34)), reply(action="status", spec=None))
    sid = svc._store.create(make(), "test", T0)
    svc._store.record_entry(sid, 1, q(0.33, 0.34), Fill(100, D(34), D(1)), "ask 0.34 below 0.35")
    svc._store.save_marks([Mark("G-LAL", T0, D("0.40"))])
    svc.chat([("user", "how is it doing?")], sid)
    asked = svc._model.prompts[0]
    assert '"total_pnl": "+5.00"' in asked and "ask 0.34 below 0.35" in asked


def test_repair_knows_everything_the_user_said_before_the_draft():
    svc = service(FakeVenue(q(0.33, 0.34)), reply())
    _, sid = svc.chat(
        [("user", "never if the spread is over 5 cents"), ("agent", "which games?"), ("user", "every game")],
        None,
    )
    assert svc.latest(sid).request == "never if the spread is over 5 cents\nevery game"


def league(**risk):
    entry = [dict(type="price_level", op="above", value=0.5)]
    exits = dict(take_profit_price=None, stop_loss_price=None)
    return make(universe=dict(team=None), entry=entry, exit=exits, risk=risk)


def test_a_preview_counts_what_the_strategy_already_holds():
    svc = service(FakeVenue(q(0.6, 0.61, market_id="A-LAL"), q(0.6, 0.61, market_id="B-NYK")))
    sid = svc._store.create(league(max_open_positions=1), "test", T0)
    svc._store.activate(sid, 1, T0, None)
    svc._store.record_entry(sid, 1, q(0.6, 0.61, market_id="A-LAL"), Fill(100, D(61), D(1)), "test")
    p = svc.preview(sid)
    assert (p.holding, list(p.would_buy), p.held_back) == (1, [], {"too many open positions": 1})
    assert len(svc.status(sid).positions) == 1 and svc.latest(sid).number == 1


def test_a_preview_says_when_the_daily_loss_stops_entries():
    svc = service(FakeVenue(q(0.6, 0.61, market_id="B-NYK")))
    sid = svc._store.create(league(max_daily_loss_usd=50), "test", T0)
    lost = q(0.6, 0.61, market_id="A-LAL")
    svc._store.record_entry(sid, 1, lost, Fill(100, D(61), D(1)), "test")
    [held] = svc._store.positions(sid)
    svc._store.record_exit(held, Fill(100, D(0), D(0)), T0, "settled at 0", settled=True)
    p = svc.preview(sid)
    assert not p.would_buy and p.held_back == {"daily loss reached $50": 1}
    assert svc.status(sid).strategy.status == "draft"
