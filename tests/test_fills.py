from decimal import ROUND_HALF_UP
from decimal import Decimal as D

from support import KALSHI_FEE

from strategy_engine.domain.fees import FeeModel
from strategy_engine.domain.fills import buy, sell
from strategy_engine.domain.market import Book

POLYMARKET_FEE = FeeModel(D("0.05"), D("0.00001"), ROUND_HALF_UP)


def test_kalshi_fee_rounds_up_to_a_hundredth_of_a_cent():
    assert KALSHI_FEE.fee([(100, D("0.35"))]) == D("1.5925")
    assert KALSHI_FEE.fee([(1, D("0.35"))]) == D("0.0160")  # 0.015925


def test_polymarket_fee_matches_its_published_table():
    assert POLYMARKET_FEE.fee([(100, D("0.50"))]) == D("1.25")
    assert POLYMARKET_FEE.fee([(1, D("0.35"))]) == D("0.01138")  # 0.011375


def test_buy_stays_in_budget_and_walks_the_book():
    book = Book(asks=[(D("0.30"), D(100)), (D("0.32"), D(100)), (D("0.40"), D(1000))])
    fill = buy(book, D(50), D("0.35"), KALSHI_FEE)
    assert fill.qty > 100 and fill.notional + fill.fee <= 50
    everything = buy(book, D(1000), D("0.35"), KALSHI_FEE)
    assert everything.qty == 200  # the 0.40 level is over the limit


def test_buy_spends_all_it_can():
    book = Book(asks=[(D("0.34"), D(10_000))])
    fill = buy(book, D(100), D("0.35"), KALSHI_FEE)
    one_more = (fill.qty + 1) * D("0.34") + KALSHI_FEE.fee([(fill.qty + 1, D("0.34"))])
    assert fill.notional + fill.fee <= 100 < one_more


def test_buy_under_the_venue_minimum_does_not_fill():
    book = Book(asks=[(D("0.30"), D("4.9"))])
    assert buy(book, D(50), D("0.35"), POLYMARKET_FEE, min_order=5) is None
    assert buy(book, D(50), D("0.35"), KALSHI_FEE).qty == 4  # fractional depth rounds down


def test_sell_can_fill_in_part():
    assert sell(Book(bids=[(D("0.20"), D(30))]), 100, KALSHI_FEE).qty == 30
