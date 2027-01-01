from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from support import ASK, T0, FakeScores, FakeVenue, make, q
from test_drafting import Scripted, reply

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.board import Board
from strategy_engine.application.service import Service
from strategy_engine.interfaces import daemon
from strategy_engine.interfaces.config import Config
from strategy_engine.interfaces.web.app import create_app
from strategy_engine.interfaces.web.schema import schema

SAY = {"turns": [{"who": "user", "text": ASK}]}
HALF = make(position_usd=50).model_dump(mode="json")


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(daemon, "start", lambda _: "")
    venue, model = FakeVenue(q(0.33, 0.34)), Scripted(reply(), reply(spec=HALF))

    def make_service():
        store = SqliteStore(tmp_path / "s.db")
        return Service(store, {venue.venue: venue}, FakeScores(), model, lambda: T0, SqliteStore)

    board = Board({venue.venue: venue}, FakeScores(), lambda: T0)
    client = TestClient(
        create_app(Config(tmp_path), make_service, board, tmp_path / "none"), base_url="http://127.0.0.1"
    )
    client.venue = venue
    with client:  # one event loop for all requests, like the real server
        yield client


def test_from_idea_to_running_strategy(web):
    sid = web.post("/api/chat", json=SAY).json()["strategy_id"]
    detail = web.get(f"/api/strategies/{sid}").json()
    assert detail["live"] is None and detail["draft"]["version"] == 1
    assert len(web.post(f"/api/strategies/{sid}/preview").json()["would_buy"]) == 1
    assert web.post(f"/api/strategies/{sid}/backtest").json()[0]["trades"] == []
    active = web.post(f"/api/strategies/{sid}/activate?version=1").json()
    assert active["summary"]["status"] == "active" and active["draft"] is None
    assert web.post(f"/api/strategies/{sid}/pause").json()["summary"]["status"] == "paused"


def test_a_draft_that_was_not_shown_cannot_be_activated(web):
    sid = web.post("/api/chat", json=SAY).json()["strategy_id"]
    web.post("/api/chat", json={"turns": [{"who": "user", "text": "make it $50"}], "strategy_id": sid})
    r = web.post(f"/api/strategies/{sid}/activate?version=1")
    assert r.status_code == 409 and "newer draft" in r.json()["detail"]


def test_errors_are_readable(web):
    assert web.get("/api/strategies/99").json() == {"detail": "Could not do that: there is no strategy 99"}
    web.venue.down = True
    assert web.post("/api/chat", json=SAY).status_code == 503


def test_many_requests_at_once(web):
    web.post("/api/chat", json=SAY)
    with ThreadPoolExecutor(16) as pool:
        codes = list(pool.map(lambda _: web.get("/api/strategies/1").status_code, range(200)))
    assert set(codes) == {200}


def test_other_sites_cannot_change_anything(web):
    sid = web.post("/api/chat", json=SAY).json()["strategy_id"]
    url = f"/api/strategies/{sid}/activate?version=1"
    assert web.post(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert web.get("/api/strategies", headers={"Host": "evil.example"}).status_code == 400
    assert web.get(f"/api/strategies/{sid}").json()["summary"]["status"] == "draft"


def test_the_page_uses_the_current_api():
    saved = Path(__file__).parents[1] / "web" / "openapi.json"
    assert saved.read_text().strip() == schema(), "run: make api"
