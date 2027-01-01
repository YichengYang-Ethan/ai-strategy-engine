from dataclasses import replace
from decimal import Decimal as D

from support import KICKOFF, T0, FakeScores, FakeVenue, daily, halftime, make, market, nfl, ny, q

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.worker import Worker, run_forever
from strategy_engine.domain.game import Game, GameState
from strategy_engine.domain.market import Bar, League, Venue


class Bench:
    def __init__(self, *venues, scores=None, start=T0):
        self.now, self.store = start, SqliteStore()
        self.worker = Worker(
            self.store, {v.venue: v for v in venues}, scores or FakeScores(), lambda: self.now
        )

    def activate(self, spec, pinned=None):
        sid = self.store.create(spec, "test", self.now)
        self.store.activate(sid, 1, self.now, pinned)
        return sid

    def tick(self, after=5):
        self.now += after
        self.worker.tick()


def test_one_venue_down_does_not_stop_the_other():
    kalshi = FakeVenue(q(0.33, 0.34))
    poly = FakeVenue(q(0.33, 0.34, m=market(venue=Venue.POLYMARKET)), venue=Venue.POLYMARKET)
    b = Bench(kalshi, poly)
    on_kalshi, on_poly = b.activate(make()), b.activate(make(universe=dict(venue="polymarket")))
    kalshi.down = True
    b.tick()
    assert not b.store.positions(on_kalshi) and len(b.store.positions(on_poly)) == 1
    kalshi.down = False
    b.tick()
    assert len(b.store.positions(on_kalshi)) == 1


def test_held_market_is_settled_after_it_leaves_the_open_list():
    venue = FakeVenue(q(0.33, 0.34))
    b = Bench(venue)
    sid = b.activate(make())
    b.tick()
    venue.quotes, venue.listed_elsewhere = [], [q(None, None, tradable=False)]  # closed, result not final
    b.tick()
    assert b.store.positions(sid)[0].is_open
    venue.listed_elsewhere = [q(None, None, tradable=False, payout=D(1))]
    b.tick()
    [p] = b.store.positions(sid)
    assert p.exit_reason == "settled at 1" and p.pnl > 0


def test_next_game_stays_on_the_game_it_was_activated_on():
    venue = FakeVenue(q(0.33, 0.34, market_id="H-LAL"))
    b = Bench(venue)
    sid = b.activate(make(universe=dict(scope="next_game")), pinned="G")
    b.tick()
    assert not b.store.positions(sid)


def test_scan_is_logged_once_and_a_missed_one_is_reported():
    venue = FakeVenue(replace(nfl(ny(29, 9)), market=market("G-BAL", league=League.NFL)))
    b = Bench(venue, scores=FakeScores(Game(KICKOFF, GameState.PRE, {})), start=ny(29, 8, 50))
    sid = b.activate(daily())
    b.tick()
    assert not b.store.positions(sid)
    b.now = ny(29, 9)
    b.tick()
    b.tick()
    assert len(b.store.positions(sid)) == 1
    assert [e.kind for e in b.store.events(sid)].count("scan") == 1
    b.now = ny(30, 14)
    b.tick()
    b.tick()
    assert [e.kind for e in b.store.events(sid)].count("scan missed") == 1


def test_pregame_price_is_read_back_from_history_once():
    game = Game(T0 - 5000, GameState.HALFTIME, {"LAL": 50, "BOS": 58})
    venue = FakeVenue(q(0.55, 0.56))
    before = [D("0.74"), D("0.76")]
    venue.bars = {
        "G-LAL": [Bar(T0 - 5060, *before, *before), Bar(T0 - 100, D("0.5"), D("0.6"), D("0.5"), D("0.6"))]
    }
    b = Bench(venue, scores=FakeScores(game))
    sid = b.activate(halftime())
    b.tick()
    b.tick()
    [p] = b.store.positions(sid)
    assert "pre-game price 0.750" in p.entry_reason and venue.history_calls == 1


def test_game_state_changes_are_logged_once(caplog):
    scores = FakeScores(Game(T0 - 5000, GameState.LIVE, {"LAL": 50, "BOS": 58}))
    b = Bench(FakeVenue(q(0.55, 0.56)), scores=scores)
    b.activate(halftime())
    caplog.set_level("INFO")
    b.tick()
    scores._game = Game(T0 - 5000, GameState.HALFTIME, {"LAL": 50, "BOS": 58})
    b.tick()
    b.tick()
    assert [r.getMessage() for r in caplog.records if "->" in r.getMessage()][1:] == [
        "G: live -> halftime {'LAL': 50, 'BOS': 58}"
    ]


def test_a_limit_that_stops_an_entry_is_reported_once():
    b = Bench(FakeVenue(q(0.28, 0.34)))
    sid = b.activate(make())
    b.tick()
    b.tick()
    assert [e.detail for e in b.store.events(sid) if e.kind == "skipped"] == ["G-LAL: spread too wide"]


def test_held_markets_are_marked_at_the_bid():
    b = Bench(FakeVenue(q(0.33, 0.34)))
    b.activate(make())
    b.tick()
    b.tick()
    assert b.store.marks()["G-LAL"].bid == D("0.33")


def test_a_position_keeps_its_exits_after_the_strategy_moves_to_another_venue():
    kalshi = FakeVenue(q(0.33, 0.34))
    poly = FakeVenue(q(0.50, 0.51, m=market("P-LAL", venue=Venue.POLYMARKET)), venue=Venue.POLYMARKET)
    b = Bench(kalshi, poly)
    sid = b.activate(make())
    b.tick()
    b.store.revise(sid, make(universe=dict(venue="polymarket")), "move", b.now)
    b.store.activate(sid, 2, b.now, None)
    kalshi.quotes = [q(0.05, 0.06)]
    poly.quotes = [q(0.33, 0.34, m=market("P-LAL", venue=Venue.POLYMARKET))]
    b.tick()
    b.tick()  # its one allowed position is free now
    old, new = b.store.positions(sid)
    assert old.venue is Venue.KALSHI and not old.is_open
    assert new.venue is Venue.POLYMARKET and new.is_open


def test_one_held_market_that_can_not_be_read_does_not_stop_other_exits():
    venue = FakeVenue(q(0.33, 0.34), q(0.33, 0.34, market_id="H-NYK"))
    b = Bench(venue)
    lal, nyk = b.activate(make()), b.activate(make(universe=dict(team="NYK")))
    b.tick()
    venue.quotes = [q(0.05, 0.06)]  # NYK is gone, and asking for it fails
    b.tick()
    b.tick()
    assert not b.store.positions(lal)[0].is_open
    assert b.store.positions(nyk)[0].is_open
    assert [e.kind for e in b.store.events(nyk)].count("no price") == 1


def test_exits_of_everybody_come_before_entries_of_anybody():
    venue = FakeVenue(q(0.50, 0.51), q(0.33, 0.34, market_id="H-NYK"))
    b, order = Bench(venue), []
    buyer, holder = b.activate(make()), b.activate(make(universe=dict(team="NYK")))
    b.tick()
    venue.quotes = [q(0.33, 0.34), q(0.05, 0.06, market_id="H-NYK")]
    look = venue.book
    venue.book = lambda m: order.append(m.id) or look(m)
    b.tick()
    assert order == ["H-NYK", "G-LAL"]
    assert len(b.store.positions(buyer)) == 1 and not b.store.positions(holder)[0].is_open


def test_time_without_a_worker_is_told_to_the_user():
    b = Bench(FakeVenue(q(0.50, 0.51)))
    sid = b.activate(make())
    b.tick()
    b.tick(after=3 * 3600)
    b.tick()
    assert [e.detail for e in b.store.events(sid) if e.kind == "worker was away"] == [
        "nothing was checked for 180 min"
    ]


def test_the_loop_survives_an_error_in_the_store():
    calls = []

    class Flaky:
        def tick(self):
            calls.append(1)
            raise RuntimeError("database is locked")

    run_forever(Flaky(), lambda: len(calls) >= 3, every=0)
    assert len(calls) == 3


def test_a_venue_that_is_down_gives_no_sign_of_life():
    venue = FakeVenue(q(0.50, 0.51))
    b = Bench(venue)
    sid = b.activate(make())
    b.tick()
    last, quotes = b.store.heartbeats()[Venue.KALSHI], venue.open_quotes
    venue.open_quotes = lambda league: 1 / 0
    for _ in range(10):
        b.tick(after=60)
    assert b.store.heartbeats()[Venue.KALSHI] == last
    venue.open_quotes = quotes
    b.tick(after=60)
    assert [e.detail for e in b.store.events(sid) if e.kind == "worker was away"] == [
        "nothing was checked for 11 min"
    ]


def test_an_outage_is_logged_when_it_starts_and_when_it_ends(caplog):
    venue = FakeVenue(q(0.33, 0.34))
    b = Bench(venue)
    b.activate(make())
    venue.down = True
    with caplog.at_level("INFO"):
        for _ in range(20):
            b.tick()
        venue.down = False
        b.tick()
    lines = [r.getMessage() for r in caplog.records]
    assert sum("does not answer" in x for x in lines) == 1 and sum("answers again" in x for x in lines) == 1
    assert not any(r.exc_info for r in caplog.records)
