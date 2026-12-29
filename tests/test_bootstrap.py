from concurrent.futures import ThreadPoolExecutor

from strategy_engine.interfaces.bootstrap import service_factory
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
