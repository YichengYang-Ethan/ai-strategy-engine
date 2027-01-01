"""Send every phrase to the real model and compare the whole strategy with the expected one.

uv run python acceptance/language.py [part of a kind]. Answers are kept, so an interrupted run goes on where it stopped,
and a change to the prompt starts a new set.
"""

import hashlib
import json
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

from phrases import Case, everything

from strategy_engine.adapters.codex import CodexCli
from strategy_engine.application import drafting
from strategy_engine.domain.strategy import StrategySpec
from strategy_engine.interfaces.bootstrap import build_service
from strategy_engine.interfaces.config import Config

SAVED = Path(__file__).parent / ".language"
REPORT = Path(__file__).parents[1] / "docs" / "language.md"
AT_ONCE = 10


def flat(s: StrategySpec) -> dict[str, Any]:
    u, x, r = s.universe, s.exit, s.risk
    entry: set[tuple[Any, ...]] = set()
    for c in s.entry:
        match c.type:
            case "price_change":
                entry.add((c.type, c.op, c.points, c.window_minutes))
            case "halftime_score":
                entry.add((c.type, c.team_is, None if c.min_margin == 1 else c.min_margin))
            case _:
                entry.add((c.type, str(c.op), c.value))
    return dict(
        venue=str(u.venue),
        league=str(u.league),
        team=u.team,
        scope=u.scope,
        before_start=u.only_before_start,
        after_start=u.only_after_start,
        within_hours=u.starts_within_hours,
        match=str(s.entry_match) if len(entry) > 1 else "all",
        entry=entry,
        usd=s.position_usd,
        schedule=(s.schedule.time, tuple(sorted(s.schedule.days))) if s.schedule else None,
        tp=x.take_profit_price,
        tp_points=x.take_profit_points,
        sl=x.stop_loss_price,
        sl_points=x.stop_loss_points,
        hold=x.max_hold_minutes,
        daily_loss=r.max_daily_loss_usd,
        daily_cap=r.max_daily_exposure_usd,
        max_open=r.max_open_positions,
        per_market=r.max_entries_per_market,
        one_team=r.one_team_per_game,
        volume=r.min_volume_24h,
        spread=r.max_spread,
        slippage=r.max_slippage,
    )


def build(f: dict[str, Any]) -> StrategySpec:
    """The opposite of flat."""
    entry: list[dict[str, Any]] = []
    for c in f["entry"]:
        if c[0] == "price_change":
            entry.append(dict(type=c[0], op=c[1], points=c[2], window_minutes=c[3]))
        elif c[0] == "halftime_score":
            entry.append(dict(type=c[0], team_is=c[1], min_margin=c[2]))
        else:
            entry.append(dict(type=c[0], op=c[1], value=c[2]))
    raw = dict(
        name="Current",
        universe=dict(
            venue=f["venue"],
            league=f["league"],
            team=f["team"],
            scope=f["scope"],
            only_before_start=f["before_start"],
            only_after_start=f["after_start"],
            starts_within_hours=f["within_hours"],
        ),
        entry_match=f["match"],
        entry=entry,
        schedule=dict(time=f["schedule"][0], days=list(f["schedule"][1])) if f["schedule"] else None,
        position_usd=f["usd"],
        exit=dict(
            take_profit_price=f["tp"],
            take_profit_points=f["tp_points"],
            stop_loss_price=f["sl"],
            stop_loss_points=f["sl_points"],
            max_hold_minutes=f["hold"],
        ),
        risk=dict(
            max_daily_loss_usd=f["daily_loss"],
            min_volume_24h=f["volume"],
            max_daily_exposure_usd=f["daily_cap"],
            max_open_positions=f["max_open"],
            max_entries_per_market=f["per_market"],
            one_team_per_game=f["one_team"],
            max_spread=f["spread"],
            max_slippage=f["slippage"],
        ),
    )
    return StrategySpec.model_validate(raw)


def differences(case: Case, reply: drafting.Reply) -> list[str]:
    if reply.action not in case.actions:
        return [f"action {reply.action}, expected {' or '.join(case.actions)}"]
    if not case.want or reply.spec is None:
        return []
    got, want = flat(reply.spec), dict(case.want)
    if want["schedule"]:
        want["schedule"] = (want["schedule"][0], tuple(sorted(want["schedule"][1])))
    return [f"{k}: {got[k]}, expected {want[k]}" for k in want if got[k] != want[k]]


def ask(case: Case, teams: drafting.Teams) -> dict[str, Any]:
    model, current = CodexCli(), build(case.base) if case.base else None
    history: list[drafting.Turn] = []
    try:
        for said in case.says:
            history.append(("user", said))
            reply = drafting.respond(model, history, current, teams)
            history.append(("agent", "\n".join([reply.message, *reply.questions, *reply.assumptions])))
    except Exception as e:
        return dict(kind=case.kind, says=case.says, wrong=[f"error {e}"[:80]], answer="")
    return dict(kind=case.kind, says=case.says, wrong=differences(case, reply), answer=history[-1][1])


def main() -> None:
    cases = [c for c in everything() if not sys.argv[1:] or sys.argv[1] in c.kind]
    teams = build_service(Config(Path(tempfile.mkdtemp())))._known_teams()
    SAVED.mkdir(exist_ok=True)
    out = SAVED / f"{hashlib.sha256(drafting.RULES.encode()).hexdigest()[:8]}.jsonl"
    done = [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else []
    seen = {(*d["says"], d["kind"]) for d in done if not str(d["wrong"]).startswith("['error")}
    todo = [c for c in cases if (*c.says, c.kind) not in seen]
    print(f"{len(cases)} phrases, {len(todo)} to ask, saved in {out}", flush=True)
    with ThreadPoolExecutor(AT_ONCE) as pool, out.open("a") as f:
        for r in pool.map(lambda c: ask(c, teams), todo):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
    last = {(*d["says"], d["kind"]): d for d in map(json.loads, out.read_text().splitlines())}
    results = [last[(*c.says, c.kind)] for c in cases]
    total, right = Counter(r["kind"] for r in results), Counter(r["kind"] for r in results if not r["wrong"])
    lines = [f"| {kind} | {right[kind]} of {total[kind]} |" for kind in total]
    lines.append(f"| **all** | **{sum(right.values())} of {len(results)}** |")
    misses = [f"- {' / '.join(r['says'])}\n  - " + "\n  - ".join(r["wrong"]) for r in results if r["wrong"]]
    print("\n".join(lines + misses))
    if len(cases) == len(everything()):
        REPORT.write_text(
            f"# Words to rules\n\nWritten by `make language` on {date.today()}. The real model turns each phrase into a strategy. "
            "Every field has to match the answer in `acceptance/phrases.py`, which was written first.\n\n"
            "| Kind | Right |\n|---|---|\n"
            + "\n".join(lines)
            + "\n\n## Misses\n\n"
            + ("\n".join(misses) or "None.")
            + "\n"
        )


if __name__ == "__main__":
    main()
