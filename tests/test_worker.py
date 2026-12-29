from dataclasses import replace
from decimal import Decimal as D

from support import KICKOFF, T0, FakeScores, FakeVenue, daily, halftime, make, market, nfl, ny, q

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.worker import Worker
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
