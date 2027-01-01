"""Builders shared by the tests."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_CEILING
from decimal import Decimal as D

import httpx

from strategy_engine.adapters.http import JsonClient
from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.engine import Engine
from strategy_engine.domain.calendar import NEW_YORK
from strategy_engine.domain.fees import FeeModel
from strategy_engine.domain.game import Game, GameState
from strategy_engine.domain.market import Book, League, Market, Quote, Venue
from strategy_engine.domain.strategy import WEEKDAYS, StrategySpec
from strategy_engine.ports import SourceUnavailable

T0 = 1_798_600_000
KALSHI_FEE = FeeModel(D("0.07"), D("0.0001"), ROUND_CEILING)
NO_EXITS = dict(take_profit_price=None, stop_loss_price=None)


ASK = "buy $100 of the Lakers every game below 35%, take profit at 60% and stop at 20%"  # what make() is


def make(**over) -> StrategySpec:
    """The Lakers strategy, with any part replaced."""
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


def halftime(**kw) -> StrategySpec:
    entry = [
        dict(type="pregame_price", op="above", value=0.70),
        dict(type="halftime_score", team_is="losing", **kw),
    ]
    return make(entry=entry, position_usd=25, exit=NO_EXITS)


def daily(**risk) -> StrategySpec:
    band = [
        dict(type="price_level", op="at_least", value=0.20),
        dict(type="price_level", op="at_most", value=0.30),
    ]
    return make(
        universe=dict(league="NFL", team=None, only_before_start=True),
        schedule=dict(time="09:00", days=WEEKDAYS),
        entry=band,
        position_usd=20,
        exit=NO_EXITS,
        risk={"max_daily_exposure_usd": 100, "max_open_positions": 20, **risk},
    )


def momentum() -> StrategySpec:
    move = dict(type="price_change", op="up_more_than", points=0.10, window_minutes=5)
    return make(entry=[move], exit={**NO_EXITS, "take_profit_points": 0.05})


def market(market_id="G-LAL", **kw) -> Market:
    event, team = market_id.rsplit("-", 1)
    base = dict(
        venue=Venue.KALSHI,
        id=market_id,
        event_id=event,
        league=League.NBA,
        team=team,
        team_name=team,
        teams=frozenset({team, "BOS"}),
        game_day=date(2026, 12, 30),
        fee=KALSHI_FEE,
        opened_at=T0 - 86400,
        closed_at=T0 + 86400,
    )
    return Market(**{**base, **kw})


def q(bid, ask, t=0, market_id="G-LAL", m=None, **kw) -> Quote:
    bid, ask = (None if x is None else D(str(x)) for x in (bid, ask))
    return Quote(m or market(market_id), T0 + t, bid, ask, **kw)


def ny(day, h, m=0) -> int:
    return int(datetime(2026, 12, day, h, m, tzinfo=NEW_YORK).timestamp())


KICKOFF = ny(31, 20)


def nfl(ts, market_id="G-BAL", bid=0.24, ask=0.25, state=GameState.PRE) -> Quote:
    return q(bid, ask, ts - T0, market_id, game=Game(KICKOFF, state, {}))


def deep(quote: Quote) -> Book:
    return Book([(quote.bid, D(100_000))], [(quote.ask, D(100_000))])


class Rig:
    """An engine with one active strategy in a throwaway store."""

    def __init__(self, spec, store=None, book=deep):
        self.store, self.spec = store or SqliteStore(), spec
        self.sid = self.store.create(spec, "test", T0)
        self.store.activate(self.sid, 1, T0, None)
        self.engine = Engine(self.store, book)

    @property
    def status(self):
        return self.store.strategy(self.sid).status

    def feed(self, *quotes):
        for x in quotes:
            self.engine.observe(x)
            self.engine.step(self.sid, 1, self.spec, x, self.status == "active")
        return self.store.positions(self.sid)


class FakeVenue:
    """A venue held in memory. Set `quotes`, `bars` or `down` to change what it answers."""

    history_limits = ""

    def __init__(self, *quotes, venue=Venue.KALSHI):
        self.venue, self.quotes = venue, list(quotes)
        self.listed_elsewhere: list[Quote] = []  # reachable by id but gone from the open list
        self.bars, self.down, self.history_calls = {}, False, 0

    def open_quotes(self, league):
        if self.down:
            raise SourceUnavailable("down")
        return [x for x in self.quotes if x.market.league == league]

    def quote(self, league, market_id):
        return next(x for x in self.quotes + self.listed_elsewhere if x.market.id == market_id)

    def book(self, m):
        return deep(self.quote(m.league, m.id))

    def settled(self, league, games):
        return self.listed_elsewhere

    def history(self, m, start, end):
        self.history_calls += 1
        return [b for b in self.bars.get(m.id, []) if start <= b.ts <= end]


class FakeScores:
    def __init__(self, game=None, past=None):
        self._game, self._past = game, past

    def game(self, m):
        return self._game

    def history(self, m, halftime):
        return self._past


def fake_http(handler, **kw) -> JsonClient:
    return JsonClient("https://example.test", per_second=1e6, transport=httpx.MockTransport(handler), **kw)
