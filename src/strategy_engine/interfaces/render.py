"""Plain text for the command line."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime

from ..application.backtest import Result
from ..application.drafting import Reply
from ..application.service import AccountStatus, Activation, Preview, Round, Status
from ..domain.account import AccountKind
from ..domain.journal import Entry
from ..domain.rules import words
from ..domain.strategy import Condition, HalftimeScore, PregamePrice, PriceChange, PriceLevel, StrategySpec

WHERE = {
    AccountKind.PAPER: "in simulation",
    AccountKind.DEMO: "on Kalshi's demo exchange",
    AccountKind.LIVE: "with REAL MONEY",
}


MARKET_ID = re.compile(r"\bKX[A-Z]+-\d\d[A-Z]{3}\d\d[A-Z]+-[A-Z]+\b|\b\w+-\w+-\w+-\d{4}-\d\d-\d\d#\w+")


def condition(c: Condition) -> str:
    match c:
        case PriceLevel():
            return f"when the ask is {words(c.op)} {c.value:.0%}"
        case PriceChange():
            way = "up" if c.op == "up_more_than" else "down"
            return f"when the midpoint is {way} more than {c.points * 100:g} points in {c.window_minutes} min"
        case PregamePrice():
            return f"when the price before the game was {words(c.op)} {c.value:.0%}"
        case HalftimeScore():
            by = f" by {c.min_margin} or more" if c.min_margin else ""
            return f"when the team is {c.team_is}{by} at halftime"


def strategy_rows(s: StrategySpec) -> list[tuple[str, str]]:
    """A strategy as (label, sentence) pairs, for any interface."""
    u, ex, r = s.universe, s.exit, s.risk
    rows = [
        (
            "Target",
            f"{u.venue.title()} {u.league} winner, {u.team or 'any team'}, {u.scope.replace('_', ' ')}",
        )
    ]
    if u.starts_within_hours:
        rows.append(("Target", f"games that start in the next {u.starts_within_hours} hours"))
    elif u.only_before_start:
        rows.append(("Target", "games that have not started"))
    elif u.only_after_start:
        rows.append(("Target", "only while the game is being played"))
    if s.schedule:
        days = "every day" if len(set(s.schedule.days)) == 7 else ", ".join(s.schedule.days)
        rows.append(("When", f"one scan at {s.schedule.time} New York time, {days}"))
    rows += [("Enter", condition(c)) for c in s.entry]
    if len(s.entry) > 1:
        rows.append(("Enter", f"when {s.entry_match} of these hold"))
    rows.append(("Size", f"up to ${s.position_usd:g} per position, fees included"))
    if ex.take_profit_price:
        rows.append(("Exit", f"take profit when the bid reaches {ex.take_profit_price:.0%}"))
    if ex.take_profit_points:
        rows.append(("Exit", f"take profit at {ex.take_profit_points * 100:g} points over entry"))
    if ex.stop_loss_price:
        rows.append(("Exit", f"stop when the bid falls to {ex.stop_loss_price:.0%}"))
    if ex.stop_loss_points:
        rows.append(("Exit", f"stop at {ex.stop_loss_points * 100:g} points under entry"))
    if ex.max_hold_minutes:
        rows.append(("Exit", f"after {ex.max_hold_minutes} min"))
    rows.append(("Exit", "otherwise hold to settlement"))
    limits = f"{r.max_open_positions} open, {r.max_entries_per_market} per market, "
    limits += f"spread up to {r.max_spread * 100:g}¢, slippage up to {r.max_slippage * 100:g}¢"
    rows.append(("Limits", limits))
    if r.one_team_per_game:
        rows.append(("Limits", "never both teams of a game at once"))
    if r.min_volume_24h:
        rows.append(
            ("Limits", f"at least {r.min_volume_24h:g} of 24h volume, as {u.venue.title()} reports it")
        )
    if r.max_daily_exposure_usd:
        rows.append(("Limits", f"${r.max_daily_exposure_usd:g} of new positions per day"))
    if r.max_daily_loss_usd:
        rows.append(("Limits", f"pause after a ${r.max_daily_loss_usd:g} loss in a day"))
    return rows


def strategy(s: StrategySpec) -> str:
    return "\n".join([s.name, *(f"  {label:<8} {text}" for label, text in strategy_rows(s))])


def reply(r: Reply) -> str:
    out = [r.message, *(f"  {i}. {q}" for i, q in enumerate(r.questions, 1))]
    if r.spec and r.action == "draft":
        out += ["", strategy(r.spec), *(f"  Assumed  {a}" for a in r.assumptions), ""]
        out.append(
            "This is a draft. /preview shows what it would buy now, /backtest tests it, /activate starts it."
        )
    return "\n".join(out)


def preview(p: Preview) -> str:
    names = ", ".join(m.id for m in p.markets[:3]) + (" and more" if len(p.markets) > 3 else "")
    out = [f"Matches {len(p.markets)} open market(s){': ' + names if names else ''}"]
    out += [f"  Data: {x}" for x in p.sources]
    if p.holding:
        out.append(f"  Holds {p.holding} already.")
    out.append(f"  {len(p.would_buy)} would be bought right now.")
    for x in p.would_buy:
        out.append(f"  {x.qty} {x.market_id} at {x.entry_price:.2f}, cost ${x.cost:.2f}. {x.entry_reason}")
    out += [f"  Held back in {n} market(s): {reason}" for reason, n in p.held_back.items()]
    if p.needs_live_history:
        out.append("  Price changes need a few minutes of live quotes, so they never show up here.")
    return "\n".join(out)


def backtest(r: Result) -> str:
    out = [f"Backtest on {r.games} settled games, {r.quotes:,} minute quotes"]
    for t in r.trades:
        out.append(f"  {t.market_id}: {t.bought} at {t.entry_price:.2f}, {t.exit_reason}, P&L ${t.pnl:+.2f}")
    out.append(f"  {len(r.trades)} trades, {r.winners} winners, total ${r.pnl:+.2f} after fees")
    out += [f"  {note}" for note in backtest_notes(r)]
    return "\n".join(out)


def backtest_notes(r: Result) -> list[str]:
    """What the reader has to know before believing the numbers."""
    out = []
    if r.skipped:
        out.append(f"No usable history for {', '.join(r.skipped)}")
    for reason, n in r.blocked.items():
        out.append(f"Held back at some point in {n} market(s): {reason}")
    if r.volume_ignored:
        out.append("The 24h volume limit was not applied, because history does not include it.")
    if r.history_limits:
        out.append(f"{r.history_limits}")
    out.append(
        "Checks the rules, not the edge: few games, and it assumes the order fits at the quoted price."
    )
    return out


def improvement(rounds: Sequence[Round]) -> str:
    out = []
    for x in rounds:
        out += [f"Version {x.version}. {backtest(x.result)}"]
        if x.explanation:
            out += [f"  {x.explanation}", ""]
    return "\n".join(out).rstrip()


def activation(a: Activation) -> str:
    return f"Strategy {a.strategy_id} version {a.version} is active {WHERE[a.account]}, watching {a.markets} market(s)."


def status(s: Status) -> str:
    st = s.strategy
    head = f"Strategy {st.id}: {st.status}"
    head += f", version {st.live_version}" if st.live_version else ", never activated"
    out = [head + (f" ({st.reason})" if st.reason else "")]
    if s.draft_version:
        out.append(f"  Version {s.draft_version} is a draft and waits for activation")
    for p in s.positions:
        if p.is_open:
            now = s.value(p)
            worth = f", ${now:+.2f} at the last bid" if now is not None else ""
            out.append(f"  Open   {p.qty} {p.market_id} at {p.entry_price:.2f}, cost ${p.cost:.2f}{worth}")
        else:
            out.append(f"  Closed {p.bought} {p.market_id}: P&L ${p.pnl:+.2f}, {p.exit_reason}")
    out.append(f"  Realized today ${s.realized_today:+.2f}")
    return "\n".join(out)


def events(rows: Sequence[Entry]) -> str:
    return "\n".join(f"  {e}" for e in rows)


def market(market_id: str) -> str:
    """KXNBAGAME-27JAN01BOSUTA-UTA becomes "UTA vs BOS, Jan 1". An id of another shape is shown as it is."""
    if m := re.fullmatch(r"[^-]+-(\d\d[A-Z]{3}\d\d)([A-Z]+)-([A-Z]+)", market_id):
        day, pair, team = datetime.strptime(m[1], "%y%b%d"), m[2], m[3]
        other = pair.removeprefix(team) if pair.startswith(team) else pair.removesuffix(team)
        return f"{team} vs {other}, {day:%b} {day.day}"
    if m := re.fullmatch(r"\w+-(\w+)-(\w+)-(\d{4}-\d\d-\d\d)#(\w+)", market_id):
        day, team = datetime.fromisoformat(m[3]), m[4]
        others = [t.upper() for t in (m[1], m[2]) if not team.startswith(t.upper())]
        versus = f" vs {others[0]}" if len(others) == 1 else ""
        return f"{team}{versus}, {day:%b} {day.day}"
    return market_id


def readable(text: str) -> str:
    """The same text with every market id in it replaced by its title."""
    return MARKET_ID.sub(lambda m: market(m[0]), text)


def account(a: AccountStatus) -> str:
    out = [f"Account: {a.kind}", f"  Cash: {'not known' if a.cash is None else f'${a.cash}'}"]
    if a.permit:
        out.append(f"  Limits: ${a.permit.per_order} per order, ${a.permit.per_day} per day")
    out.append(f"  Bought today: ${a.spent_today:.2f}")
    if a.missing:
        out.append(f"  The exchange holds less than our records in: {', '.join(a.missing)}")
    out.append(f"  {'Ready' if a.ready else f'Not ready: {a.problem}'}")
    return "\n".join(out)
