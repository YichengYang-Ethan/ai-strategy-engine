import json

import pytest
from support import ASK, make

from strategy_engine.adapters.codex import strict_schema
from strategy_engine.application.drafting import DraftingError, Reply, respond
from strategy_engine.application.numbers import second_look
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
    out = respond(model, [("user", ASK)], None, TEAMS)
    assert out.spec.universe.team == "LAL" and "LAK is not a NBA team" in model.prompts[1]


def test_team_must_have_a_market_on_the_chosen_venue():
    model = Scripted(reply({"venue": "polymarket"}), reply())
    respond(model, [("user", ASK)], None, TEAMS)
    assert "on polymarket" in model.prompts[1]


def test_an_account_without_a_venue_does_not_accept_a_strategy_for_it():
    whole_league = {"venue": "polymarket", "team": None}
    model = Scripted(reply(whole_league), reply())
    respond(model, [("user", ASK)], None, {Venue.KALSHI: TEAMS[Venue.KALSHI]})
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


def test_a_wrong_number_goes_back_once():
    """The real model once wrote 0.99 for "cash out at 90" and said 90 in its message."""
    wrong = reply(spec=json.loads(make(exit=dict(take_profit_price=0.99)).model_dump_json()))
    model = Scripted(wrong, reply())
    out = respond(model, [("user", ASK)], None, TEAMS)
    assert out.spec.exit.take_profit_price == 0.60
    assert "the user never typed these: take profit is 99" in model.prompts[1]
    assert "the spec doesn't have them: 60" in model.prompts[1]


def test_a_number_that_was_worked_out_is_accepted_the_second_time():
    half = reply(spec=json.loads(make(position_usd=50).model_dump_json()))
    model = Scripted(half, half)
    assert respond(model, [("user", "halve it")], make(), TEAMS).spec.position_usd == 50


@pytest.mark.parametrize(
    "said",
    [ASK, "lakers <.35 $100 tp .60 sl .2 all games", "每一场低于35%就买100美元的湖人 60%止盈 20%止损"],
)
def test_matching_numbers_need_no_second_look(said):
    assert second_look(make(), None, [said]) == ""


def test_an_edit_is_checked_against_what_changed():
    edited = make(position_usd=75)
    assert second_look(edited, make(), [ASK, "make it $75"]) == ""
    assert "position size is 75" in second_look(edited, make(), [ASK, "make it $57"])
    assert "doesn't have them: 50" in second_look(
        edited, make(), [ASK, "$75 and pause after losing $50 a day"]
    )
