import json

import pytest
from support import make

from strategy_engine.adapters.codex import strict_schema
from strategy_engine.application.drafting import DraftingError, Reply, respond
from strategy_engine.domain.market import League, Venue

TEAMS = {Venue.KALSHI: {League.NBA: {"LAL": "Los Angeles L"}}, Venue.POLYMARKET: {League.NBA: {}}}


class Scripted:
    """A model that gives these answers in order and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def complete(self, prompt, schema):
        self.prompts.append(prompt)
        return self.answers.pop(0)


def reply(universe=(), **kw):
    spec = json.loads(make().model_dump_json())
    spec["universe"].update(universe)
    base = dict(action="draft", message="ok", questions=[], assumptions=[], spec=spec)
    return json.dumps({**base, **kw})


def test_model_gets_its_error_back_and_fixes_it():
    model = Scripted(reply({"team": "LAK"}), reply())
    out = respond(model, [("user", "buy the Lakers")], None, TEAMS)
    assert out.spec.universe.team == "LAL" and "LAK is not a NBA team" in model.prompts[1]


def test_team_must_have_a_market_on_the_chosen_venue():
    model = Scripted(reply({"venue": "polymarket"}), reply())
    respond(model, [("user", "x")], None, TEAMS)
    assert "on polymarket" in model.prompts[1]


def test_an_account_without_a_venue_does_not_accept_a_strategy_for_it():
    whole_league = {"venue": "polymarket", "team": None}
    model = Scripted(reply(whole_league), reply())
    respond(model, [("user", "x")], None, {Venue.KALSHI: TEAMS[Venue.KALSHI]})
    assert "can only trade on kalshi" in model.prompts[1]


def test_gives_up_instead_of_guessing():
    with pytest.raises(DraftingError):
        respond(Scripted("{}", "{}", "{}"), [("user", "x")], None, TEAMS)


def test_schema_is_strict_all_the_way_down():
    def check(node):
        if isinstance(node, dict):
            assert "default" not in node
            if "properties" in node:
                assert node["required"] == list(node["properties"]) and node["additionalProperties"] is False
            for v in node.values():
                check(v)
        elif isinstance(node, list):
            for v in node:
                check(v)

    check(strict_schema(Reply.model_json_schema()))
