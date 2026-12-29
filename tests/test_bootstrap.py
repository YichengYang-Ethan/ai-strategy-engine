from concurrent.futures import ThreadPoolExecutor

from strategy_engine.domain.market import Venue
from strategy_engine.interfaces.bootstrap import build_workers, service_factory
from strategy_engine.interfaces.config import Config


def test_many_requests_on_a_new_database(tmp_path):
    make = service_factory(Config(tmp_path / "new"))

    def open_and_read(_):
        svc = make()
        try:
            return svc.all_status()
        finally:
            svc.close()

    with ThreadPoolExecutor(16) as pool:
        assert list(pool.map(open_and_read, range(200))) == [[]] * 200


def test_every_venue_has_its_own_worker(tmp_path):
    """A slow venue then only holds up itself."""
    paper, demo = Config(tmp_path), Config(tmp_path, "demo")
    demo.home.mkdir()
    assert [list(w._venues) for w in build_workers(paper)] == [[Venue.KALSHI], [Venue.POLYMARKET]]
    assert [list(w._venues) for w in build_workers(demo)] == [[Venue.KALSHI]]
