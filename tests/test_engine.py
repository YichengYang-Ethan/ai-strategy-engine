from decimal import Decimal as D

import pytest
from support import NO_EXITS, T0, Rig, daily, deep, halftime, make, momentum, nfl, ny, q

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.desk import Block
from strategy_engine.application.engine import Engine
from strategy_engine.domain.game import Game, GameState
from strategy_engine.domain.market import Book
from strategy_engine.domain.strategy import StrategySpec


def test_take_profit_and_stop():
    [p] = Rig(make()).feed(q(0.40, 0.41), q(0.33, 0.34, 60), q(0.61, 0.62, 120))
    assert p.exit_reason.startswith("take profit") and p.pnl > 0
    [p] = Rig(make()).feed(q(0.33, 0.34), q(0.12, 0.13, 60))
    assert p.exit_reason.startswith("stop") and not p.is_open


def test_level_itself_does_not_trigger():
    assert not Rig(make()).feed(q(0.34, 0.35))


def test_partial_exit_keeps_the_rest_open():
    books = iter(
        [Book(asks=[(D("0.34"), D(100))]), Book(bids=[(D("0.60"), D(40))]), Book(bids=[(D("0.60"), D(999))])]
    )
    rig = Rig(make(), book=lambda _: next(books))
    [p] = rig.feed(q(0.33, 0.34), q(0.60, 0.61, 60))
    assert p.qty == 60 and p.is_open
    [p] = rig.feed(q(0.60, 0.61, 120))
    assert p.qty == 0 and not p.is_open


def test_restart_does_not_buy_twice(tmp_path):
    path = tmp_path / "s.db"
    rig = Rig(make(), SqliteStore(path))
    rig.feed(q(0.33, 0.34))
    again = Engine(SqliteStore(path), deep)
    again.observe(q(0.33, 0.34, 60))
    again.step(rig.sid, 1, rig.spec, q(0.33, 0.34, 60), True)
    assert len(SqliteStore(path).positions(rig.sid)) == 1


def test_pause_stops_entries_but_not_exits():
    rig = Rig(make(risk=dict(max_open_positions=5)))
    rig.feed(q(0.33, 0.34))
    rig.store.set_status(rig.sid, "paused", T0 + 30, "user")
    [p] = rig.feed(q(0.30, 0.31, 60, "H-LAL"), q(0.15, 0.16, 90))
    assert p.exit_reason.startswith("stop")


def test_daily_loss_pauses_the_strategy():
    rig = Rig(make(risk=dict(max_daily_loss_usd=30)))
    assert len(rig.feed(q(0.33, 0.34), q(0.15, 0.16, 60), q(0.33, 0.34, 120, "H-LAL"))) == 1
    assert rig.status == "paused"


def test_daily_loss_counts_open_positions():
    rig = Rig(make(exit=dict(stop_loss_price=None), risk=dict(max_daily_loss_usd=30, max_open_positions=5)))
    rig.feed(q(0.33, 0.34), q(0.15, 0.16, 60), q(0.33, 0.34, 60, "H-LAL"))
    assert rig.status == "paused"


def test_loss_limit_pauses_without_waiting_for_an_entry():
    rig = Rig(make(exit=dict(stop_loss_price=None), risk=dict(max_daily_loss_usd=30)))
    rig.feed(q(0.33, 0.34), q(0.15, 0.16, 60), q(0.80, 0.81, 60, "H-LAL"))
    assert rig.status == "paused"


def test_daily_exposure_cap():
    rig = Rig(make(risk=dict(max_daily_exposure_usd=150, max_open_positions=5)))
    assert len(rig.feed(q(0.33, 0.34), q(0.33, 0.34, 0, "H-LAL"))) == 1


@pytest.mark.parametrize(("volume", "bought"), [(None, 0), (D(999), 0), (D(1000), 1)])
def test_unknown_volume_is_not_enough_volume(volume, bought):
    rig = Rig(make(risk=dict(min_volume_24h=1000)))
    assert len(rig.feed(q(0.33, 0.34, volume_24h=volume))) == bought


@pytest.mark.parametrize("payout", [D(1), D(0), D("0.5")])
def test_settlement_closes_the_position(payout):
    rig = Rig(make(exit=NO_EXITS))
    [p] = rig.feed(q(0.33, 0.34), q(None, None, 60, tradable=False, payout=payout))
    assert p.proceeds == p.bought * payout and not p.is_open


def test_an_edit_does_not_change_exits_of_an_open_position():
    rig = Rig(make())
    rig.feed(q(0.33, 0.34))
    looser = make(exit=dict(stop_loss_price=0.05))
    number = rig.store.revise(rig.sid, looser, "looser stop", T0)
    rig.store.activate(rig.sid, number, T0, None)
    rig.engine.step(rig.sid, number, looser, q(0.15, 0.16, 60), True)
    assert not rig.store.positions(rig.sid)[0].is_open


def test_momentum_needs_the_whole_window():
    assert not Rig(momentum()).feed(q(0.40, 0.42), q(0.55, 0.57, 60))
    path = [q(0.40, 0.42, 60 * i) for i in range(5)] + [q(0.53, 0.55, 300)]
    [p] = Rig(momentum()).feed(*path)
    assert p.entry_price == D("0.55")


def test_a_data_gap_is_not_momentum():
    assert not Rig(momentum()).feed(q(0.40, 0.42), q(0.55, 0.57, 3000))


def at_half(lal, bos, state=GameState.HALFTIME, pregame="0.75"):
    game = Game(T0 - 5000, state, {"LAL": lal, "BOS": bos})
    return q(0.55, 0.56, game=game, pregame=pregame and D(pregame))


def test_halftime_buys_a_losing_favorite():
    [p] = Rig(halftime()).feed(at_half(50, 58))
    assert p.cost <= 25


@pytest.mark.parametrize(
    "quote",
    [
        at_half(58, 50),
        at_half(50, 50),
        at_half(50, 58, state=GameState.LIVE),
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
    assert not Rig(daily()).feed(nfl(ny(29, 9), state=GameState.LIVE))
    assert not Rig(daily()).feed(q(0.24, 0.25, ny(29, 9) - T0))


def test_missing_score_feed_does_not_use_up_the_scan():
    late = nfl(ny(29, 9, 10))
    assert len(Rig(daily()).feed(q(0.24, 0.25, ny(29, 9) - T0, "G-BAL"), late)) == 1


def test_failed_order_book_does_not_use_up_the_scan():
    answers = iter([ConnectionError("down"), None])

    def book(quote):
        if error := next(answers):
            raise error
        return deep(quote)

    rig = Rig(daily(), book=book)
    with pytest.raises(ConnectionError):
        rig.feed(nfl(ny(29, 9)))
    assert len(rig.feed(nfl(ny(29, 9, 1)))) == 1


def test_a_take_profit_never_sells_below_its_target():
    thin = Book([(D("0.60"), D(1)), (D("0.05"), D(100_000))], [(D("0.62"), D(100_000))])
    rig = Rig(make(), book=lambda x: thin if x.bid == D("0.60") else deep(x))
    rig.feed(q(0.33, 0.34))
    [p] = rig.feed(q(0.60, 0.62, 5))
    assert p.is_open and p.bought - p.qty == 1
    assert p.proceeds < D("0.60") and p.proceeds > D("0.55")


def test_a_stop_takes_any_bid_because_it_has_to_get_out():
    thin = Book([(D("0.20"), D(1)), (D("0.05"), D(100_000))], [(D("0.22"), D(100_000))])
    rig = Rig(make(), book=lambda x: thin if x.bid == D("0.20") else deep(x))
    rig.feed(q(0.33, 0.34))
    [p] = rig.feed(q(0.20, 0.22, 5))
    assert not p.is_open


def test_after_a_restart_a_held_market_without_a_bid_stops_new_entries():
    spec = make(
        universe=dict(team=None), exit=NO_EXITS, risk=dict(max_open_positions=5, max_daily_loss_usd=50)
    )
    rig = Rig(spec)
    rig.feed(q(0.33, 0.34))
    again = Engine(rig.store, deep)  # a new process remembers no prices
    other = q(0.33, 0.34, 10, market_id="H-NYK")
    for x in (q(None, None, 5), other):
        again.observe(x)
        again.step(rig.sid, 1, spec, x, True)
    assert len(rig.store.positions(rig.sid)) == 1
    assert {b for _, _, b in again.blocked} == {Block.LOSS_UNKNOWN}
    assert rig.status == "active"  # not known to be a loss, so not paused


def test_a_scan_whose_order_failed_tries_again_in_its_window():
    empty = Book([(D("0.24"), D(10))], [])
    rig = Rig(daily(), book=lambda x: empty if x.ts == ny(29, 9) else deep(x))
    rig.feed(nfl(ny(29, 9)))
    assert not rig.store.positions(rig.sid)
    assert len(rig.feed(nfl(ny(29, 9, 1)))) == 1
    assert len(rig.feed(nfl(ny(29, 9, 2)))) == 1


def test_never_both_teams_of_a_game_when_the_rule_says_so():
    entry = [dict(type="price_level", op="above", value=0.5)]
    exits = dict(take_profit_price=None, stop_loss_price=None)

    def bought(one_team):
        risk = dict(max_open_positions=5, one_team_per_game=one_team)
        rig = Rig(make(universe=dict(team=None), entry=entry, exit=exits, risk=risk))
        rig.feed(q(0.6, 0.61, market_id="G-LAL"), q(0.6, 0.61, t=60, market_id="G-BOS"))
        rig.feed(q(0.6, 0.61, t=60, market_id="H-NYK"))
        return [p.market_id for p in rig.store.positions(rig.sid)], {r for _, _, r in rig.engine.blocked}

    assert bought(True) == (["G-LAL", "H-NYK"], {"already holds the other team"})
    assert bought(False) == (["G-LAL", "G-BOS", "H-NYK"], set())


def test_rules_approved_before_the_one_team_limit_keep_working_as_approved():
    old = make().model_dump(mode="json")
    del old["risk"]["one_team_per_game"]
    assert StrategySpec.model_validate(old).risk.one_team_per_game is False


def test_does_not_buy_what_the_stop_would_sell_at_once():
    rig = Rig(make())  # under 35%, stop at 20%
    assert rig.feed(q(0.11, 0.12)) == []
    assert {r for _, _, r in rig.engine.blocked} == {Block.PAST_EXIT}
    [p] = rig.feed(q(0.30, 0.31, t=60))  # back inside the band, so the rule may still be used
    assert p.entry_price == D("0.31")


def test_does_not_buy_when_the_take_profit_can_never_be_reached():
    entry = [dict(type="price_level", op="above", value=0.5)]
    exits = dict(take_profit_price=None, stop_loss_price=None, take_profit_points=0.05)
    rig = Rig(make(entry=entry, exit=exits))
    assert rig.feed(q(0.94, 0.95)) == []
    assert {r for _, _, r in rig.engine.blocked} == {Block.NO_ROOM}
    assert len(rig.feed(q(0.93, 0.94, t=60))) == 1


def test_a_stop_in_points_counts_from_what_was_paid():
    entry = [dict(type="price_level", op="below", value=0.5)]
    rig = Rig(make(entry=entry, exit={**NO_EXITS, "stop_loss_points": 0.05}))
    assert rig.feed(q(0.35, 0.40)) == []  # the spread alone is five points
    rig.feed(q(0.39, 0.40, t=60))
    [p] = rig.feed(q(0.36, 0.37, t=120))
    assert p.is_open and p.entry_price == D("0.40")
    [p] = rig.feed(q(0.35, 0.36, t=180))
    assert p.exit_reason == "stop: bid 0.35 at or below 0.35"


def test_only_after_start_waits_for_the_game_to_be_played():
    rig = Rig(make(universe=dict(only_after_start=True)))

    def at(t, state, start=100):
        return rig.feed(q(0.30, 0.31, t=t, game=Game(T0 + start, state, {})))

    assert at(0, GameState.PRE) == []
    assert at(120, GameState.PRE) == []  # late start
    assert at(130, GameState.OFF) == []
    assert at(140, GameState.FINAL) == []
    assert rig.feed(q(0.30, 0.31, t=150)) == []  # nothing known about the game
    assert len(at(160, GameState.LIVE)) == 1


def test_a_new_market_filling_up_is_not_a_rising_price():
    """Kalshi, DET against SAC, 2027-01-01: bids arrived over four minutes and the ask never left 71 cents."""
    rig = Rig(momentum())
    for t, bid in ((0, 0.30), (60, 0.52), (120, 0.61), (180, 0.69), (240, 0.70), (300, 0.70)):
        assert rig.feed(q(bid, 0.71, t=t)) == []
    rig.feed(q(0.70, 0.71, t=480))
    assert len(rig.feed(q(0.82, 0.83, t=780))) == 1  # a real move from a tight quote still counts
