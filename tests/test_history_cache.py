from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from threading import Barrier

from support import FakeVenue, market

from strategy_engine.adapters.history_cache import CachedHistory
from strategy_engine.domain.market import Bar

M = market()
BAR = Bar(M.opened_at + 60, None, D("0.31"), D("0.30"), D("0.31"))


def whole(cache):
    return cache.history(M, M.opened_at, M.closed_at)


def test_a_finished_market_is_fetched_once(tmp_path):
    venue = FakeVenue()
    venue.bars = {M.id: [BAR]}
    cache = CachedHistory(venue, tmp_path)
    assert whole(cache) == whole(cache) == [BAR] and venue.history_calls == 1


def test_an_empty_answer_is_asked_for_again(tmp_path):
    venue = FakeVenue()
    cache = CachedHistory(venue, tmp_path)
    assert whole(cache) == []
    venue.bars = {M.id: [BAR]}
    assert whole(cache) == [BAR]


def test_two_requests_for_the_same_game_at_once(tmp_path):
    together = Barrier(8)

    class Slow(FakeVenue):
        def history(self, m, start, end):
            together.wait(5)
            return [BAR]

    cache = CachedHistory(Slow(), tmp_path)
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(lambda _: whole(cache), range(8))) == [[BAR]] * 8
    assert [f.suffix for f in (tmp_path / "kalshi").iterdir()] == [".json"]
