import asyncio

import pytest
from mcp import Client
from support import ASK, T0, FakeScores, FakeVenue, q
from test_drafting import Scripted, reply

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.service import Service
from strategy_engine.interfaces import cli
from strategy_engine.interfaces.agent_tools import create_server
from strategy_engine.interfaces.config import Config


class Agent:
    """Another program's AI agent, connected through the real protocol."""

    def __init__(self, folder):
        self.venue, model = FakeVenue(q(0.33, 0.34)), Scripted(reply(), reply())
        self.open = lambda: Service(
            SqliteStore(folder / "s.db"),
            {self.venue.venue: self.venue},
            FakeScores(),
            model,
            lambda: T0,
            SqliteStore,
        )
        self.server = create_server(Config(folder), self.open)

    def ask(self, work):
        async def run():
            async with Client(self.server) as client:
                return await work(client)

        return asyncio.run(run())

    def call(self, tool, **args):
        return self.ask(lambda c: c.call_tool(tool, args))


@pytest.fixture
def agent(tmp_path):
    return Agent(tmp_path)


def test_an_agent_can_do_everything_except_approve(agent):
    tools = {t.name for t in agent.ask(lambda c: c.list_tools()).tools}
    assert tools == {
        "draft_strategy",
        "list_strategies",
        "get_strategy",
        "preview_strategy",
        "test_strategy",
        "pause_strategy",
        "resume_strategy",
    }
    sid = agent.call("draft_strategy", idea=ASK).structured_content["strategy_id"]
    assert len(agent.call("preview_strategy", strategy_id=sid).structured_content["would_buy"]) == 1
    assert not agent.call("test_strategy", strategy_id=sid).is_error
    refused = agent.call("resume_strategy", strategy_id=sid)  # not a way around approval
    assert refused.is_error and "only a paused strategy" in refused.content[0].text
    assert agent.call("get_strategy", strategy_id=sid).structured_content["summary"]["status"] == "draft"


def test_an_agent_can_pause_and_resume_what_a_person_approved(agent):
    sid = agent.call("draft_strategy", idea=ASK).structured_content["strategy_id"]
    agent.open().activate(sid)
    for tool, status in (("pause_strategy", "paused"), ("resume_strategy", "active")):
        assert agent.call(tool, strategy_id=sid).structured_content["summary"]["status"] == status


def test_an_agent_is_told_what_went_wrong(agent):
    unknown = agent.call("get_strategy", strategy_id=99)
    assert unknown.is_error and "there is no strategy 99" in unknown.content[0].text
    agent.venue.down = True
    offline = agent.call("draft_strategy", idea=ASK)
    assert offline.is_error and "Try again in a moment" in offline.content[0].text


def test_agents_never_get_the_live_account(monkeypatch, tmp_path):
    monkeypatch.setenv("SE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["se", "--account", "live", "mcp"])
    with pytest.raises(SystemExit, match="paper and demo"):
        cli.main()
