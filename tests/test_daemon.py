"""The worker as a real process, on an empty database, so it has no reason to call anybody."""

import subprocess
import sys

import pytest

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.domain.market import Venue
from strategy_engine.interfaces import daemon
from strategy_engine.interfaces.config import Config


@pytest.fixture
def config(tmp_path):
    c = Config(tmp_path)
    yield c
    daemon.stop(c)


def test_there_is_never_a_second_worker(config):
    assert "started" in daemon.start(config)
    first = daemon.running_pid(config)
    assert "already running" in daemon.start(config)
    cmd = [sys.executable, "-m", daemon.MODULE, "worker", "run"]
    env = {"SE_HOME": str(config.base), "PATH": "/usr/bin:/bin"}
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=20, check=False)
    assert "another worker holds the lock" in p.stderr
    assert daemon.running_pid(config) == first

    assert "stopped" in daemon.stop(config)
    assert daemon.running_pid(config) is None
    assert set(SqliteStore(config.database).heartbeats()) == set(Venue)  # one loop per venue
