"""The language model's only job: turn chat into a draft spec, a question, or a management action."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import ValidationError

from ..domain.market import League, Venue
from ..domain.strategy import StrategySpec, Strict
from ..ports import LanguageModel
from .numbers import second_look

Teams = Mapping[Venue, Mapping[League, Mapping[str, str]]]  # team code -> name
Turn = tuple[str, str]  # (who, text)
REMEMBER = 12  # turns of the conversation the model sees


class Reply(Strict):
    action: Literal["draft", "clarify", "status", "preview", "backtest", "pause", "resume", "unsupported"]
    message: str
    questions: list[str]
    assumptions: list[str]
    spec: StrategySpec | None


class DraftingError(RuntimeError):
    """The model could not produce a valid answer."""


RULES = """You turn a user's trading idea into a strategy spec for a prediction market engine.
You never place orders and never activate a strategy. The user does that with a separate command.
Do not run commands or read files. Everything you need is in this message.

Choose one action:
- draft: you can write a complete spec. For an edit, return the whole spec with only the requested changes.
- clarify: the answer would change what gets traded and has no safe default. Ask at most three short questions.
- unsupported: the idea needs something the spec can't express. Say what is missing in message.
- status: the user asks how the current strategy is doing or why it did something. Answer the question in message,
  with numbers from "Current state" only. If the answer is not there, say so. Never guess a price or a profit.
- preview: the user asks what it would buy now. backtest: the user asks to test it on past games. The result is shown
  after your message, so say only that you are running it.
- If the user only agrees with the current strategy ("yes", "ok", "looks good"), nothing changes, so do not draft it
  again. Use status and say which version waits for the Activate button, or that it is already running.
- pause, resume: the user asks for that. Activation is a button the user presses. You can't do it, so say that.

What the spec can express, for winner markets of NBA and NFL games on Kalshi or Polymarket:
- Entry on a price level (the ask), a midpoint change over a window, the price just before the game, or the score at
  halftime. The halftime score is about the team the contract is for.
- A daily or weekly scan at a set time, or watching all the time (schedule null).
- Only games that have not started, optionally within some hours of the start, or only games being played.
- Exits of the whole position on price, points gained or lost since entry, or time, and the limits in the risk object.
Not supported yet: scores at any time other than halftime, news, injuries, season or title markets, selling NO, a stop that
moves with the price, selling part of a position, sizes other than a fixed dollar amount.
Never approximate an unsupported condition with a different one.

Conventions:
- Probabilities and prices are the same thing, from 0.01 to 0.99. "35%" is 0.35. "Ten points" is 0.10.
- One strategy trades on one venue. If the user names none, use kalshi and say so in assumptions. If they want both
  venues, say in message that this takes two strategies and draft the first one.
- team is a code from the list below for that venue. Never invent one.
- If the user names a team but not which games, ask whether they mean the next game only or every game.
  Do not ask if they already said.
- "Drops below 35%" means the ask is under 0.35 at that moment. Record this in assumptions.
- If the user did not state a limit, use these and list the ones that matter in assumptions: entry_match all,
  max_open_positions 1 for one team and 5 for a whole league, max_entries_per_market 1, max_spread 0.05,
  max_slippage 0.02, one_team_per_game true. Leave the other limits null.
- one_team_per_game: only one team can win, so holding both locks in a loss. For a whole league say in assumptions that
  it won't buy a team while it holds the opponent. Set it to false only if the user wants both sides.
- Do not add an exit the user did not ask for. If there is no stop loss, say so in assumptions.
- "Low liquidity" with no number: use min_volume_24h 1000 and say so in assumptions. The unit is the
  venue's own reported volume.
- "Between 20 and 30 cents" is two price levels, at_least 0.20 and at_most 0.30.
- A favorite costs more than 0.50 and an underdog less. Add a level for it only if the user's numbers don't imply it.
- "Before the game" has two meanings. When it says when to buy ("buy the underdog before the game", "before tipoff"),
  set only_before_start and use the current price. When it says what the price was, for a buy made later ("was above
  70% before the game and is losing now"), use pregame_price, never the current price.
- "Live", "in game", "once it has started": set only_after_start. Leave it false with halftime_score or
  pregame_price, which can only happen then.
- min_margin is null unless the user gives a margin. "More than 5" is min_margin 6.
- A stop or target given as a price ("stop at 20%", "cut losses at 20 cents") is stop_loss_price or take_profit_price.
  One counted from the entry ("5 points below my entry", "down 5 cents") is stop_loss_points or take_profit_points.
  "Up 20%" or "if I lose 20%" can mean 20 points or 20 percent of the money. Ask which one. A return on the money
  can't be expressed unless it works out to points, so say that.
- Betting against a team means buying its opponent in that game. The spec can't say that for one named team, so that is
  unsupported.
- Keep max_slippage at 0.02 when the user gives a price limit. An entry never pays more than the user's own level.
- American odds are prices: +200 is 0.33, -150 is 0.60. Say the converted price in assumptions.
- schedule.time is New York time. Convert other zones. "Every morning" with no time is 09:00, say so in assumptions.
- A scan for "upcoming" games sets only_before_start. Leave starts_within_hours null unless the user gives a horizon.
- For a schedule on a whole league use max_open_positions 20. If the limits allow fewer markets than match, games
  that start soonest go first. Say so in assumptions, and say that the same market is bought once, not every day.
- Halving size halves position_usd.
- questions is empty unless action is clarify. spec is null unless action is draft.
- Write message in plain, short English.
"""


def respond(
    model: LanguageModel,
    history: Sequence[Turn],
    current: StrategySpec | None,
    teams: Teams,
    state: str = "none",
    tries: int = 3,
) -> Reply:
    """Ask the model, check the answer, and send any error back for another try.

    A draft with a number the user never typed goes back once. The second answer counts, since "halve it" is fine.
    """
    chat = "\n".join(f"{who}: {text}" for who, text in history[-REMEMBER:])
    base = (
        f"{RULES}\nTeams with open markets, by venue and league (code: name):\n{json.dumps(teams)}\n\n"
        f"Current strategy spec: {current.model_dump_json() if current else 'none'}\n\nCurrent state: {state}\n\nConversation:\n{chat}\n"
    )
    schema, prompt, problem, looked = Reply.model_json_schema(), base, "", False
    said = [text for who, text in history if who == "user"]
    for left in reversed(range(tries)):
        raw = model.complete(prompt, schema)
        try:
            reply = Reply.model_validate_json(raw)
        except ValidationError as e:
            problem = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
        else:
            problem = _problem(reply, teams, current)
            doubt = (
                second_look(reply.spec, current, said)
                if reply.spec and left and not (problem or looked)
                else ""
            )
            if not problem and not doubt:
                return reply
            if doubt:
                looked = True
                prompt = (
                    f"{base}\nYour last answer: {raw}\nCheck its numbers again: {doubt}.\n"
                    "If you worked a number out from the user's words, or it isn't about the strategy, answer the same "
                    "again. If it is a mistake, correct it.\n"
                )
                continue
        prompt = (
            f"{base}\nYour last answer was rejected: {problem}\nLast answer: {raw}\n"
            "Fix it. If the user's own numbers contradict each other, use clarify and ask, do not change them.\n"
        )
    raise DraftingError(f"no valid strategy after {tries} tries: {problem}")


class Fix(Strict):
    """New values for limits that stopped the strategy from trading. Null keeps the current value."""

    max_spread: float | None
    max_slippage: float | None
    max_open_positions: int | None
    explanation: str


FIX_RULES = """A trading strategy was tested on finished games. Its entry rule came true, but a limit stopped entries.
Decide whether that limit should change. Do not run commands or read files.

- Change a limit only if the user never gave it. If the user asked for it in any message below, keep it.
- Change only limits that show up in the test result, by as little as is likely to be enough.
- max_spread goes up to 0.10 and max_slippage up to 0.05. Beyond that the price is no longer the one that was tested.
- You are fixing a rule that could not trade. Never change anything to improve profit.
- If nothing should change, set every value to null.
- explanation: one or two short, plain sentences for the user. Say what stopped the entries and what you changed.
"""


def propose_fix(
    model: LanguageModel, spec: StrategySpec, requests: Sequence[str], findings: str
) -> tuple[StrategySpec, str]:
    """The spec with adjusted limits, or the same spec when nothing should change. Only limits can change."""
    said = "\n".join(f"- {r}" for r in requests)
    raw = model.complete(
        f"{FIX_RULES}\nWhat the user said:\n{said}\n\nStrategy: {spec.model_dump_json()}\n\nTest result: {findings}\n",
        Fix.model_json_schema(),
    )
    try:
        fix = Fix.model_validate_json(raw)
        limits = fix.model_dump(exclude={"explanation"}, exclude_none=True)
        if limits.get("max_spread", 0) > 0.10 or limits.get("max_slippage", 0) > 0.05:
            raise ValueError("limit out of range")
        risk = {**spec.risk.model_dump(), **limits}
        return StrategySpec.model_validate({**spec.model_dump(), "risk": risk}), fix.explanation
    except ValueError as e:  # pydantic's errors are ValueErrors too
        raise DraftingError(f"no usable fix: {e}") from e


def _problem(reply: Reply, teams: Teams, current: StrategySpec | None) -> str:
    """What the schema can't check. Empty when the answer is usable."""
    if reply.action == "draft":
        if reply.spec is None:
            return "action is draft but spec is null"
        u = reply.spec.universe
        if u.venue not in teams:
            return f"this account can only trade on {', '.join(teams)}. Tell the user"
        if u.team and u.team not in teams.get(u.venue, {}).get(u.league, {}):
            return f"{u.team} is not a {u.league} team with an open market on {u.venue}"
    if reply.action == "clarify" and not reply.questions:
        return "action is clarify but questions is empty"
    if reply.action in ("status", "preview", "backtest", "pause", "resume") and current is None:
        return f"there is no current strategy to {reply.action}"
    return ""
