"""Entry and exit rules as plain functions of a quote. Each returns the reason it fired, or None."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from .calendar import scan_is_due
from .game import GameState
from .market import Quote
from .records import Position
from .strategy import (
    Condition,
    Exit,
    HalftimeScore,
    Match,
    Op,
    PregamePrice,
    PriceChange,
    PriceLevel,
    StrategySpec,
)

D = Decimal
Move = Callable[[Quote, int], Decimal | None]  # midpoint change over this many seconds


@dataclass(frozen=True, slots=True)
class ExitSignal:
    why: str
    floor: Decimal | None = None  # sell no lower than this. None means get out at any bid


def dec(x: float) -> Decimal:
    """Through str, so 0.35 becomes exactly 0.35."""
    return D(str(x))


def compare(x: Decimal, op: Op, value: float) -> bool:
    v = dec(value)
    match op:
        case Op.BELOW:
            return x < v
        case Op.ABOVE:
            return x > v
        case Op.AT_LEAST:
            return x >= v
        case Op.AT_MOST:
            return x <= v


def words(op: Op) -> str:
    return op.value.replace("_", " ")


def is_time_to_look(spec: StrategySpec, q: Quote) -> bool:
    """Schedule and game-start filters. An unknown start time counts as no."""
    u = spec.universe
    if u.only_before_start:
        if q.game is None or q.game.state is not GameState.PRE or q.ts >= q.game.start:
            return False
        if u.starts_within_hours and q.game.start - q.ts > u.starts_within_hours * 3600:
            return False
    if u.only_after_start:
        playing = q.game is not None and q.game.state in (GameState.LIVE, GameState.HALFTIME)
        if not playing or q.game is None or q.ts < q.game.start:
            return False
    return spec.schedule is None or scan_is_due(spec.schedule, q.ts)


def entry_reason(spec: StrategySpec, q: Quote, move: Move) -> str | None:
    if q.bid is None or q.ask is None:
        return None
    hits = [_condition(c, q, q.ask, move) for c in spec.entry]
    fired = all(hits) if spec.entry_match is Match.ALL else any(hits)
    return ", ".join(h for h in hits if h) if fired else None


def _condition(c: Condition, q: Quote, ask: Decimal, move: Move) -> str | None:
    match c:
        case PriceLevel():
            return f"ask {ask:.2f} {words(c.op)} {c.value:.2f}" if compare(ask, c.op, c.value) else None
        case PriceChange():
            change = move(q, c.window_minutes * 60)
            if change is None or (change if c.op == "up_more_than" else -change) <= dec(c.points):
                return None
            return f"midpoint moved {change * 100:+.1f} points in {c.window_minutes} min"
        case PregamePrice():
            if q.pregame is None or not compare(q.pregame, c.op, c.value):
                return None
            return f"pre-game price {q.pregame:.3f} {words(c.op)} {c.value:.2f}"
        case HalftimeScore():
            return _halftime(c, q)


def _halftime(c: HalftimeScore, q: Quote) -> str | None:
    if q.game is None or q.game.state is not GameState.HALFTIME:
        return None
    margin = q.game.margin(q.market.team)
    if margin is None:
        return None
    if c.team_is == "tied":
        return "tied at halftime" if margin == 0 else None
    lead = margin if c.team_is == "winning" else -margin
    return f"{c.team_is} by {lead} at halftime" if lead >= (c.min_margin or 1) else None


def highest_entry_price(spec: StrategySpec, ask: Decimal) -> Decimal:
    """The price cap on a buy: the signal price plus slippage, never above the user's own level."""
    cap = ask + dec(spec.risk.max_slippage)
    if spec.levels_bind:
        cap = min([cap, *(dec(v) for v in spec.entry_ceilings)])
    return cap


def exit_prices(ex: Exit, pos: Position) -> tuple[Decimal | None, Decimal | None]:
    """(take profit, stop loss) as prices. Points count from what the position really paid."""
    profits = []
    if ex.take_profit_price:
        profits.append(dec(ex.take_profit_price))
    if ex.take_profit_points:
        profits.append(pos.entry_price + dec(ex.take_profit_points))
    stop = dec(ex.stop_loss_price) if ex.stop_loss_price else None
    if ex.stop_loss_points:
        stop = pos.entry_price - dec(ex.stop_loss_points)
    return min(profits, default=None), stop


def past_exit(ex: Exit, bid: Decimal, ask: Decimal) -> bool:
    """Whether a position bought now would be sold on the next look, for the spread and two fees."""
    stop, target = ex.stop_loss_price, ex.take_profit_price
    if ex.stop_loss_points and ask - bid >= dec(ex.stop_loss_points):
        return True  # the spread alone is as wide as the stop
    return bool((stop and bid <= dec(stop)) or (target and bid >= dec(target)))


def exit_signal(ex: Exit, pos: Position, q: Quote) -> ExitSignal | None:
    """A stop or a time limit has to get out, so it takes any bid. A take profit waits for its price."""
    if q.bid is not None:
        target, stop = exit_prices(ex, pos)
        if stop is not None and q.bid <= stop:
            return ExitSignal(f"stop: bid {q.bid:.2f} at or below {stop:.2f}")
        if ex.take_profit_price and q.bid >= dec(ex.take_profit_price):
            return ExitSignal(f"take profit: bid {q.bid:.2f} at or above {ex.take_profit_price:.2f}", target)
        if ex.take_profit_points and q.bid >= pos.entry_price + dec(ex.take_profit_points):
            text = f"take profit: bid {q.bid:.2f} is {ex.take_profit_points * 100:g} points over entry"
            return ExitSignal(text, target)
    if ex.max_hold_minutes and q.ts - pos.opened_at >= ex.max_hold_minutes * 60:
        return ExitSignal(f"held {ex.max_hold_minutes} min")
    return None
