"""Plain text for the command line."""

from __future__ import annotations

from collections.abc import Sequence

from ..application.backtest import Result
from ..application.drafting import Reply
from ..application.service import Activation, Preview, Round, Status
from ..domain.records import Event
from ..domain.rules import words
from ..domain.strategy import Condition, HalftimeScore, PregamePrice, PriceChange, PriceLevel, StrategySpec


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
    if ex.max_hold_minutes:
        rows.append(("Exit", f"after {ex.max_hold_minutes} min"))
    rows.append(("Exit", "otherwise hold to settlement"))
    limits = f"{r.max_open_positions} open, {r.max_entries_per_market} per market, "
    limits += f"spread up to {r.max_spread * 100:g}c, slippage up to {r.max_slippage * 100:g}c"
    rows.append(("Limits", limits))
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
            "This is a draft. /preview shows what it would buy now, /backtest tests it, "
            "/activate starts it in simulation."
        )
    return "\n".join(out)


def preview(p: Preview) -> str:
    names = ", ".join(m.id for m in p.markets[:3]) + (" and more" if len(p.markets) > 3 else "")
    out = [f"Matches {len(p.markets)} open market(s){': ' + names if names else ''}"]
    out += [f"  Data: {x}" for x in p.sources]
    out.append(f"  {len(p.would_buy)} would be bought right now.")
    for x in p.would_buy:
        out.append(f"  {x.qty} {x.market_id} at {x.entry_price:.2f}, cost ${x.cost:.2f}. {x.entry_reason}")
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
    return f"Strategy {a.strategy_id} version {a.version} is active in simulation, watching {a.markets} market(s)."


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


def events(rows: Sequence[Event]) -> str:
    return "\n".join(f"  {e.kind}: {e.detail}" for e in rows)
