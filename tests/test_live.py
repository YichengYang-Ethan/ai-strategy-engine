"""Checks our reading of the real public APIs. Run with: make live"""

import pytest

from strategy_engine.adapters.kalshi import Kalshi
from strategy_engine.adapters.polymarket import Polymarket
from strategy_engine.domain.market import League

pytestmark = pytest.mark.live


def by_game(quotes):
    return {(x.market.game_day, x.market.team): x for x in quotes}


@pytest.mark.parametrize("league", list(League))
def test_both_venues_agree_on_finished_games(league):
    a, b = by_game(Kalshi().settled(league, 10)), by_game(Polymarket().settled(league, 10))
    both = a.keys() & b.keys()
    assert both and all(a[k].payout == b[k].payout for k in both)


@pytest.mark.parametrize("venue", [Kalshi(), Polymarket()], ids=lambda v: v.venue.value)
def test_book_and_history_can_be_read(venue):
    quotes = [x for x in venue.open_quotes(League.NBA) if x.mid]
    if not quotes:
        pytest.skip("no open NBA market with a two-sided quote")
    m = quotes[0].market
    book = venue.book(m)
    assert book.bids[0][0] < book.asks[0][0]
    assert venue.history(m, m.opened_at, quotes[0].ts)
