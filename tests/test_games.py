import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal as D

import httpx
import pytest
from pydantic import ValidationError
from test_engine import T0, Rig, make, q

from strategy_engine import backtest
from strategy_engine.scores import Game, History, Scores
from strategy_engine.store import DAY_ZONE

EVERY = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def halftime(**kw):
    entry = [
        dict(type="pregame_price", op="above", value=0.70),
        dict(type="halftime_score", team_is="losing", **kw),
    ]
    return make(entry=entry, position_usd=25, exit=dict(take_profit_price=None, stop_loss_price=None))


def at_half(lal, bos, state="halftime", pregame="0.75"):
    return q(
        0.55, 0.56, game=Game(T0 - 5000, state, {"LAL": lal, "BOS": bos}), pregame=pregame and D(pregame)
    )


def test_halftime_buys_a_losing_favorite():
    [p] = Rig(halftime()).feed(at_half(50, 58))
    assert D(p["cost"]) <= 25


@pytest.mark.parametrize(
    "quote",
    [
        at_half(58, 50),
        at_half(50, 50),
        at_half(50, 58, state="live"),
        at_half(50, 58, pregame="0.70"),
        at_half(50, 58, pregame=None),
        q(0.55, 0.56),
    ],
    ids=["winning", "tied", "not halftime", "exactly 70%", "pre-game price unknown", "no score feed"],
)
def test_halftime_stays_out(quote):
    assert not Rig(halftime()).feed(quote)


def test_halftime_margin():
    assert not Rig(halftime(min_margin=10)).feed(at_half(50, 58))
    assert Rig(halftime(min_margin=8)).feed(at_half(50, 58))


def ny(day, h, m=0):
    return int(datetime(2026, 12, day, h, m, tzinfo=DAY_ZONE).timestamp())


KICKOFF = ny(31, 20)


def daily(**risk):
    band = [
        dict(type="price_level", op="at_least", value=0.20),
        dict(type="price_level", op="at_most", value=0.30),
    ]
    return make(
        universe=dict(league="NFL", team=None, only_before_start=True),
        schedule=dict(time="09:00", days=EVERY),
        entry=band,
        position_usd=20,
        exit=dict(take_profit_price=None, stop_loss_price=None),
        risk={"max_daily_exposure_usd": 100, "max_open_positions": 20, **risk},
    )


def nfl(ts, ticker="G-BAL", bid=0.24, ask=0.25, state="pre"):
    return q(bid, ask, ts - T0, ticker, game=Game(KICKOFF, state, {}))


def test_scan_runs_only_in_its_window():
    assert not Rig(daily()).feed(nfl(ny(29, 8, 59)), nfl(ny(29, 9, 31)))
    assert len(Rig(daily()).feed(nfl(ny(29, 9)))) == 1


def test_scan_looks_once_so_a_later_price_does_not_count():
    assert not Rig(daily()).feed(nfl(ny(29, 9), ask=0.35), nfl(ny(29, 9, 5)))


def test_scan_looks_again_the_next_day_but_does_not_buy_twice():
    assert len(Rig(daily()).feed(nfl(ny(29, 9), ask=0.35), nfl(ny(30, 9)))) == 1
    assert len(Rig(daily()).feed(nfl(ny(29, 9)), nfl(ny(30, 9)))) == 1


def test_band_includes_both_ends():
    assert Rig(daily()).feed(nfl(ny(29, 9), bid=0.19, ask=0.20))
    assert Rig(daily()).feed(nfl(ny(29, 9), bid=0.29, ask=0.30))
    assert not Rig(daily()).feed(nfl(ny(29, 9), bid=0.30, ask=0.31))


def test_daily_cap_allows_five_twenties():
    quotes = [nfl(ny(29, 9), f"G{i}-BAL") for i in range(8)]
    assert len(Rig(daily()).feed(*quotes)) == 5


def test_started_or_unknown_games_are_left_out():
    assert not Rig(daily()).feed(nfl(ny(29, 9), state="live"))
    assert not Rig(daily()).feed(q(0.24, 0.25, ny(29, 9) - T0))


def test_missing_score_feed_does_not_use_up_the_scan():
    late = nfl(ny(29, 9, 10))
    assert len(Rig(daily()).feed(q(0.24, 0.25, ny(29, 9) - T0, "G-BAL"), late)) == 1


def test_contradictory_timing_is_rejected():
    with pytest.raises(ValidationError):
        make(entry=[dict(type="halftime_score", team_is="losing")], schedule=dict(time="09:00", days=EVERY))
    with pytest.raises(ValidationError):
        make(schedule=dict(time="9am", days=EVERY))


def test_loss_limit_pauses_without_waiting_for_an_entry():
    rig = Rig(make(exit=dict(stop_loss_price=None), risk=dict(max_daily_loss_usd=30)))
    rig.feed(q(0.33, 0.34), q(0.15, 0.16, 60), q(0.80, 0.81, 60, "H-LAL"))
    assert rig.store.strategy(rig.sid)["status"] == "paused"


def candle(ts, bid, ask):
    side = lambda p: {"open_dollars": str(p), "close_dollars": str(p)}  # noqa: E731
    return {"end_period_ts": ts, "yes_bid": side(bid), "yes_ask": side(ask)}


def market(ticker, close, result):
    iso = datetime.fromtimestamp(close, DAY_ZONE).isoformat()
    return {"ticker": ticker, "event_ticker": "G", "close_time": iso, "result": result}


def test_backtest_replays_halftime():
    start = T0
    past = History(start, start + 4000, start + 5000, {"LAL": 40, "BOS": 55})
    rows = [candle(start - 60, 0.74, 0.76), candle(start + 3000, 0.5, 0.51), candle(start + 4030, 0.40, 0.41)]
    rows += [candle(start + 4090, 0.42, 0.43), candle(start + 6000, 0.9, 0.91)]
    r = backtest.run(halftime(), [(market("G-LAL", start + 9000, "yes"), rows, past)])
    [t] = r.trades
    assert t["entry"] == D("0.43") and t["pnl"] > 0  # signal at 0.41, filled on the next minute


def test_backtest_scan_uses_the_last_quote_before_nine():
    past = History(KICKOFF, None, None, {})
    rows = [candle(ny(29, 8, 40), 0.24, 0.25), candle(ny(29, 11), 0.5, 0.51)]
    r = backtest.run(daily(), [(market("G-BAL", KICKOFF + 9000, "no"), rows, past)])
    [t] = r.trades
    assert t["entry"] == D("0.25") and t["opened"] == ny(29, 9)


def event(home, away, name="STATUS_HALFTIME", state="in"):
    side = lambda t, s: {"team": {"abbreviation": t}, "score": s}  # noqa: E731
    return {
        "id": "1",
        "date": "2026-12-30T03:30Z",
        "status": {"type": {"name": name, "state": state}, "period": 2},
        "competitions": [{"competitors": [side(home, "50"), side(away, "61")]}],
    }


def scores(handler):
    return Scores(httpx.Client(base_url="https://example.test", transport=httpx.MockTransport(handler)))


def test_espn_codes_map_to_kalshi():
    s = scores(lambda _: httpx.Response(200, json={"events": [event("GS", "NO")]}))
    g = s.game("NBA", "KXNBAGAME-26DEC29NOPGSW", {"GSW", "NOP"})
    assert g.state == "halftime" and g.margin("GSW") == -11


def test_score_feed_failure_gives_no_game_and_backs_off():
    calls = []

    def down(req):
        calls.append(req)
        return httpx.Response(500)

    s = scores(down)
    for _ in range(5):
        assert s.game("NBA", "KXNBAGAME-26DEC29NOPGSW", {"GSW", "NOP"}) is None
    assert len(calls) == 1


def test_threads_share_one_score_request():
    calls = []

    def slow(req):
        calls.append(req)
        time.sleep(0.05)
        return httpx.Response(200, json={"events": [event("GS", "NO")]})

    s = scores(slow)
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: s.game("NBA", "KXNBAGAME-26DEC29NOPGSW", {"GSW", "NOP"}), range(4)))
    assert all(got) and len(calls) == 1
