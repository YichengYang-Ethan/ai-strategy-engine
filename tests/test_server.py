"""The server mode as a real process, the way a container runs it."""

import os
import signal
import socket
import subprocess
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from support import T0, FakeScores, FakeVenue, q

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.board import Board
from strategy_engine.application.service import Service
from strategy_engine.domain.account import AccountKind
from strategy_engine.interfaces import daemon
from strategy_engine.interfaces.config import Config
from strategy_engine.interfaces.server import refusal
from strategy_engine.interfaces.web.app import create_app

PASSWORD = "correct horse battery"


def until(check, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := check():
            return found
        time.sleep(0.1)
    raise AssertionError("it never happened")


def answer(client, path, **kw):
    try:
        return client.get(path, **kw)
    except httpx.TransportError:
        return None


@pytest.fixture
def page(tmp_path):
    venue = FakeVenue(q(0.33, 0.34))

    def make_service():
        store = SqliteStore(tmp_path / "s.db")
        return Service(store, {venue.venue: venue}, FakeScores(), None, lambda: T0, SqliteStore)

    board = Board({venue.venue: venue}, FakeScores(), lambda: T0)
    return TestClient(create_app(Config(tmp_path), make_service, board, tmp_path / "none", PASSWORD))


def test_nothing_but_the_health_check_works_without_the_password(page):
    wrong = [None, ("me", "wrong"), ("me", ""), ("me", PASSWORD + "x")]
    assert {page.get("/api/strategies", auth=a).status_code for a in wrong} == {401}
    assert page.get("/api/strategies", headers={"Authorization": "Basic %%%"}).status_code == 401
    assert page.post("/api/strategies/1/activate?version=1").status_code == 401
    assert page.get("/api/strategies", auth=("me", PASSWORD)).status_code == 200
    health = page.get("/healthz")
    assert health.status_code == 503 and health.json() == {"worker": False, "seconds_since_last_pass": None}


def test_another_site_cannot_use_a_signed_in_browser(page):
    stolen = {"Sec-Fetch-Site": "cross-site"}
    assert page.post("/api/strategies/1/pause", headers=stolen, auth=("me", PASSWORD)).status_code == 403


def test_it_refuses_to_open_up_without_a_good_password(tmp_path):
    assert "SE_PASSWORD" in refusal(Config(tmp_path))
    assert "SE_PASSWORD" in refusal(Config(tmp_path, password="short"))
    assert "live account" in refusal(Config(tmp_path, AccountKind.LIVE, PASSWORD))
    assert refusal(Config(tmp_path, password=PASSWORD)) == ""
    assert PASSWORD not in repr(Config(tmp_path, password=PASSWORD))


def test_a_dead_worker_comes_back_and_a_stop_is_clean(tmp_path):
    config = Config(tmp_path)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cmd = [sys.executable, "-m", daemon.MODULE, "serve", "--host", "127.0.0.1", "--port", str(port)]
    env = {**os.environ, "SE_HOME": str(tmp_path), "SE_PASSWORD": PASSWORD}
    server = subprocess.Popen(cmd, env=env, stderr=subprocess.PIPE, text=True)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}") as client:
            until(lambda: (r := answer(client, "/healthz")) and r.status_code == 200)
            first = daemon.running_pid(config)
            os.kill(first, signal.SIGKILL)
            second = until(lambda: (pid := daemon.running_pid(config)) != first and pid)
            until(lambda: client.get("/healthz").status_code == 200)
            assert second != first
        server.send_signal(signal.SIGTERM)
        _, log = server.communicate(timeout=daemon.PATIENCE)
    finally:
        server.kill()
        daemon.stop(config)
    assert server.returncode == 0 and daemon.running_pid(config) is None
    assert "no worker is running, starting one" in log and "worker stopped" in log
