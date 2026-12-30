from support import T0

from strategy_engine.domain.journal import SKIPPED, Entry, held_back, read
from strategy_engine.domain.records import Event

DAY = 86400


def skip(market, reason="spread too wide", ts=T0):
    return Event(ts, SKIPPED, held_back(market, reason))


def test_skips_for_one_reason_are_one_entry_and_each_market_is_named_once():
    [entry] = read([skip("A"), skip("B", ts=T0 + 5), skip("A", ts=T0 + 9)], 20)
    assert entry == Entry(T0 + 9, SKIPPED, "spread too wide", ("A", "B"))


def test_reasons_are_kept_apart():
    rows = [skip("A"), skip("B", "too many open positions"), skip("C")]
    assert [e.markets for e in read(rows, 20)] == [("B",), ("C", "A")]


def test_a_trade_or_a_new_day_starts_a_new_entry():
    rows = [skip("A"), Event(T0, "bought", "10 A"), skip("B"), skip("C", ts=T0 + DAY)]
    assert [e.kind for e in read(rows, 20)] == [SKIPPED, "bought", SKIPPED, SKIPPED]


def test_the_limit_counts_entries_and_keeps_the_newest():
    rows = [Event(T0, "bought", "10 A"), *[skip(f"M{i}") for i in range(100)], Event(T0, "sold", "10 A")]
    assert [e.kind for e in read(rows, 2)] == [SKIPPED, "sold"]


def test_text_names_a_few_markets_and_counts_the_rest():
    [entry] = read([skip(m) for m in "EDCBA"], 20)
    assert str(entry) == "skipped: spread too wide (A, B, C and 2 more)"
    assert str(Entry(T0, "paused", "paused by user")) == "paused: paused by user"
