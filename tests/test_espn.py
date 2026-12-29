import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from support import fake_http, market

from strategy_engine.adapters.espn import Espn

GAME = market("G-GSW", teams=frozenset({"GSW", "NOP"}))


def event(home, away, name="STATUS_HALFTIME", state="in"):
    side = lambda t, s: {"team": {"abbreviation": t}, "score": s}  # noqa: E731
    return {
        "id": "1",
        "date": "2026-12-30T03:30Z",
        "status": {"type": {"name": name, "state": state}, "period": 2},
        "competitions": [{"competitors": [side(home, "50"), side(away, "61")]}],
    }


def espn(handler):
    return Espn(fake_http(handler, attempts=1))


def test_team_codes_are_translated():
    g = espn(lambda _: httpx.Response(200, json={"events": [event("GS", "NO")]})).game(GAME)
    assert g.state == "halftime" and g.margin("GSW") == -11


def test_failure_gives_no_game_and_backs_off():
    calls = []

    def down(req):
        calls.append(req)
        return httpx.Response(500)

    s = espn(down)
    assert [s.game(GAME) for _ in range(5)] == [None] * 5
    assert len(calls) == 1


def test_threads_share_one_request():
    calls = []

    def slow(req):
        calls.append(req)
        time.sleep(0.05)
        return httpx.Response(200, json={"events": [event("GS", "NO")]})

    s = espn(slow)
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: s.game(GAME), range(4)))
    assert all(got) and len(calls) == 1


def test_a_test_asks_again_even_if_the_live_feed_just_failed():
    answers = [httpx.Response(500), httpx.Response(200, json={"events": [event("GS", "NO")]})]
    s = espn(lambda _: answers.pop(0))
    assert s.game(GAME) is None
    assert s.history(GAME, halftime=False) is not None
