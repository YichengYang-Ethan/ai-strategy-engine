from support import FakeVenue, halftime, make, momentum, q
from test_drafting import reply
from test_service import service

from strategy_engine.interfaces import cli, daemon, render
from strategy_engine.interfaces.config import Config


def test_a_whole_conversation(monkeypatch, capsys, tmp_path):
    started = []
    monkeypatch.setattr(daemon, "start", lambda c: started.append(c) or "Worker started")
    svc = service(FakeVenue(q(0.33, 0.34)), reply(), reply(action="status", spec=None))
    lines = iter(
        ["buy the Lakers", "/preview", "/backtest", "/activate", "how is it going", "/pause", "/log"]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(lines, "/quit"))
    cli.chat(svc, Config(tmp_path), None)
    out = capsys.readouterr().out
    assert "This is a draft" in out and "1 would be bought right now" in out
    assert "0 trades" in out and "version 1 is active in simulation" in out
    assert "paused by user" in out and len(started) == 1


def test_refusals_are_told_and_the_chat_goes_on(monkeypatch, capsys, tmp_path):
    venue = FakeVenue()
    svc = service(venue, reply(), reply())
    lines = iter(["/activate", "buy the Lakers", "buy the Lakers"])

    def typed(_):
        line = next(lines, "/quit")
        venue.down = line == "buy the Lakers" and svc._teams is None and not venue.quotes
        return line

    monkeypatch.setattr("builtins.input", typed)
    cli.chat(svc, Config(tmp_path), None)
    out = capsys.readouterr().out
    assert "No strategy yet" in out and "try again in a moment" in out


def test_every_condition_reads_as_a_sentence():
    text = "\n".join(render.strategy(s) for s in (make(), momentum(), halftime(min_margin=5)))
    for words in ("ask is below 35%", "up more than 10 points in 5 min", "losing by 5 or more at halftime"):
        assert words in text
