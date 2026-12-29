"""The language model's only job: turn chat into a draft spec, a question, or a management action."""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from .spec import StrategySpec, Strict

Ask = Callable[[str, dict], str]


class Reply(Strict):
    action: Literal["draft", "clarify", "status", "pause", "resume", "unsupported"]
    message: str
    questions: list[str]
    assumptions: list[str]
    spec: StrategySpec | None


class AgentError(RuntimeError):
    pass


RULES = """You turn a user's trading idea into a strategy spec for a simulated prediction market engine.
You never place orders and never activate a strategy. The user does that with a separate command.
Do not run commands or read files. Everything you need is in this message.

Choose one action:
- draft: you can write a complete spec. For an edit, return the whole spec with only the requested changes.
- clarify: the answer would change what gets traded and has no safe default. Ask at most three short questions.
- unsupported: the idea needs something the spec can't express. Say what is missing in message.
- status, pause, resume: the user asks for that about the current strategy.

What the spec can express, for winner markets of NBA and NFL games on Kalshi:
- Entry on a price level (the ask), a midpoint change over a window, the price just before the game, or the score at
  halftime. The halftime score is about the team the contract is for.
- A daily or weekly scan at a set time, or watching all the time (schedule null).
- Only games that have not started, optionally within some hours of the start.
- Exits on price, points gained, or time, and the limits in the risk object.
Not supported yet: scores at any time other than halftime, news, injuries, season or title markets, selling NO.
Never approximate an unsupported condition with a different one.

Conventions:
- Probabilities and prices are the same thing, from 0.01 to 0.99. "35%" is 0.35. "Ten points" is 0.10.
- team is a code from the list below. Never invent one.
- If the user names a team but not which games, ask whether they mean the next game only or every game.
  Do not ask if they already said.
- "Drops below 35%" means the ask is under 0.35 at that moment. Record this in assumptions.
- If the user did not state a limit, use these and list the ones that matter in assumptions: entry_match all,
  max_open_positions 1 for one team and 5 for a whole league, max_entries_per_market 1, max_spread 0.05,
  max_slippage 0.02. Leave the other limits null.
- Do not add an exit the user did not ask for. If there is no stop loss, say so in assumptions.
- "Low liquidity" with no number: use min_volume_24h 1000 and say so in assumptions.
- "Between 20 and 30 cents" is two price levels, at_least 0.20 and at_most 0.30.
- A favorite costs more than 0.50 and an underdog less. Add a level for it only if the user's numbers don't imply it.
- "Before the game" means pregame_price, never the current price. min_margin is null unless the user gives a margin.
- schedule.time is New York time. Convert other zones. "Every morning" with no time is 09:00, say so in assumptions.
- A scan for "upcoming" games sets only_before_start. Leave starts_within_hours null unless the user gives a horizon.
- For a schedule on a whole league use max_open_positions 20. If the limits allow fewer markets than match, games
  that start soonest go first. Say so in assumptions, and say that the same market is bought once, not every day.
- Halving size halves position_usd.
- questions is empty unless action is clarify. spec is null unless action is draft.
- Write message in plain, short English.
"""


def strict_schema(model: type) -> dict:
    """Structured output needs every property required and no defaults."""

    def walk(node):
        if isinstance(node, dict):
            node.pop("default", None)
            node.pop("title", None) if not isinstance(node.get("title"), dict) else None
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"])
                node["additionalProperties"] = False
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        return node

    return walk(model.model_json_schema())


def codex(prompt: str, schema: dict, timeout: int = 180) -> str:
    """Use the signed-in Codex CLI, read only, in an empty folder. No API key is needed or read."""
    with tempfile.TemporaryDirectory() as tmp:
        sf, out = Path(tmp, "schema.json"), Path(tmp, "reply.json")
        sf.write_text(json.dumps(schema))
        cmd = ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "-C", tmp]
        cmd += ["-c", 'model_reasoning_effort="low"', "--output-schema", str(sf), "-o", str(out), "-"]
        try:
            r = subprocess.run(
                cmd, input=prompt, capture_output=True, text=True, check=False, timeout=timeout
            )
        except subprocess.TimeoutExpired as e:
            raise AgentError(f"the model did not answer within {timeout}s") from e
        if r.returncode or not out.exists():
            raise AgentError(f"codex failed: {(r.stderr or r.stdout).strip()[-400:]}")
        return out.read_text()


def respond(
    history: list[tuple[str, str]],
    current: str | None,
    teams: dict[str, dict[str, str]],
    ask: Ask = codex,
    tries: int = 3,
) -> Reply:
    """Ask the model, check the answer, and send any error back for another try."""
    chat = "\n".join(f"{who}: {text}" for who, text in history[-12:])
    base = (
        f"{RULES}\nTeams with open markets (code: name):\n{json.dumps(teams)}\n\n"
        f"Current strategy spec: {current or 'none'}\n\nConversation:\n{chat}\n"
    )
    schema, prompt, problem = strict_schema(Reply), base, ""
    for _ in range(tries):
        raw = ask(prompt, schema)
        try:
            reply = Reply.model_validate_json(raw)
            problem = check(reply, teams, current)
        except ValidationError as e:
            problem = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
        if not problem:
            return reply
        prompt = (
            f"{base}\nYour last answer was rejected: {problem}\nLast answer: {raw}\n"
            "Fix it. If the user's own numbers contradict each other, use clarify and ask, do not change them.\n"
        )
    raise AgentError(f"no valid strategy after {tries} tries: {problem}")


def check(reply: Reply, teams: dict[str, dict[str, str]], current: str | None) -> str:
    if reply.action == "draft":
        if reply.spec is None:
            return "action is draft but spec is null"
        u = reply.spec.universe
        if u.team and u.team not in teams.get(u.league, {}):
            return f"{u.team} is not a {u.league} team with an open market"
    if reply.action == "clarify" and not reply.questions:
        return "action is clarify but questions is empty"
    if reply.action in ("status", "pause", "resume") and current is None:
        return f"there is no current strategy to {reply.action}"
    return ""
