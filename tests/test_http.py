import time

import httpx
import pytest
from support import fake_http

from strategy_engine.ports import SourceUnavailable


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    asked = []
    monkeypatch.setattr(time, "sleep", asked.append)
    return asked


def test_rate_limit_is_retried():
    codes = iter([429, 503, 200])
    assert fake_http(lambda _: httpx.Response(next(codes), json={"ok": 1})).get("/x") == {"ok": 1}


def test_our_own_mistake_is_not_retried():
    calls = []

    def bad_request(req):
        calls.append(req)
        return httpx.Response(400)

    with pytest.raises(SourceUnavailable, match="HTTP 400"):
        fake_http(bad_request).get("/x")
    assert len(calls) == 1


def test_waits_as_long_as_the_server_asks(waits):
    answers = iter([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json={})])
    fake_http(lambda _: next(answers)).get("/x")
    assert 6 < max(waits) <= 7
