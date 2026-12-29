from decimal import Decimal as D

from support import KICKOFF, T0, daily, halftime, make, market, ny, q

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.backtest import Replay, run
from strategy_engine.domain.game import GameHistory
from strategy_engine.domain.market import Bar


def bar(ts, bid, ask):
    b, a = D(str(bid)), D(str(ask))
    return Bar(ts, b, a, b, a)


def finished(market_id, closed_at, payout):
    return q(None, None, m=market(market_id, closed_at=closed_at), tradable=False, payout=D(payout))


def test_replays_halftime():
    past = GameHistory(T0, T0 + 4000, T0 + 5000, {"LAL": 40, "BOS": 55})
    bars = [bar(T0 - 60, 0.74, 0.76), bar(T0 + 3000, 0.5, 0.51), bar(T0 + 4030, 0.40, 0.41)]
    bars += [bar(T0 + 4090, 0.42, 0.43), bar(T0 + 6000, 0.9, 0.91)]
    r = run(halftime(), [Replay(finished("G-LAL", T0 + 9000, 1), bars, past)], SqliteStore())
    [t] = r.trades
    assert t.entry_price == D("0.43") and t.pnl > 0  # signal at 0.41, filled on the next minute


def test_scan_uses_the_last_quote_before_nine():
    bars = [bar(ny(29, 8, 40), 0.24, 0.25), bar(ny(29, 11), 0.5, 0.51)]
    data = [Replay(finished("G-BAL", KICKOFF + 9000, 0), bars, GameHistory(KICKOFF))]
    [t] = run(daily(), data, SqliteStore()).trades
    assert t.entry_price == D("0.25") and t.opened_at == ny(29, 9)


def test_no_fill_when_the_next_quote_is_far_away():
    bars = [bar(T0, 0.33, 0.34), bar(T0 + 3600, 0.50, 0.51)]
    assert not run(make(), [Replay(finished("G-LAL", T0 + 9000, 1), bars)], SqliteStore()).trades


def test_says_what_it_could_not_replay():
    spec = make(risk=dict(min_volume_24h=1000))
    data = [Replay(finished("G-LAL", T0 + 9000, 1), [])]
    r = run(spec, data, SqliteStore(), history_limits="midpoints only")
    assert r.skipped == ["G-LAL"] and r.volume_ignored and r.history_limits == "midpoints only"
