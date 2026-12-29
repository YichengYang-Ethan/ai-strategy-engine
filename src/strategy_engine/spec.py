"""The strategy spec: everything the engine is allowed to do, in one typed object."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SERIES = {"NBA": "KXNBAGAME", "NFL": "KXNFLGAME"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Universe(Strict):
    venue: Literal["kalshi"]
    league: Literal["NBA", "NFL"]
    team: str | None = Field(None, description="Kalshi team code such as LAL. Null means every team.")
    scope: Literal["next_game", "every_game"]
    only_before_start: bool = Field(False, description="Enter only games that have not started")
    starts_within_hours: int | None = Field(None, ge=1, le=336, description="Needs only_before_start")


Op = Literal["below", "above", "at_least", "at_most"]


class PriceLevel(Strict):
    """The price a buyer would pay now (the ask), compared with a level."""

    type: Literal["price_level"]
    op: Op
    value: float = Field(ge=0.01, le=0.99)


class PriceChange(Strict):
    """Change in the midpoint over a window, in probability points. 0.10 is ten points."""

    type: Literal["price_change"]
    op: Literal["up_more_than", "down_more_than"]
    points: float = Field(ge=0.01, le=0.98)
    window_minutes: int = Field(ge=1, le=240)


class PregamePrice(Strict):
    """The contract's midpoint just before the scheduled start. Only known once the game has started."""

    type: Literal["pregame_price"]
    op: Op
    value: float = Field(ge=0.01, le=0.99)


class HalftimeScore(Strict):
    """True only during halftime, for the team the contract is about."""

    type: Literal["halftime_score"]
    team_is: Literal["losing", "winning", "tied"]
    min_margin: int | None = Field(None, ge=1, le=60, description="Losing or winning by at least this much")


DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class Schedule(Strict):
    """Look for entries once per market at this time. Exits are still checked all day."""

    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="24-hour clock, New York time")
    days: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]] = Field(min_length=1)


class Exit(Strict):
    take_profit_price: float | None = Field(None, ge=0.01, le=0.99)
    take_profit_points: float | None = Field(None, ge=0.01, le=0.98, description="Gain over the entry price")
    stop_loss_price: float | None = Field(None, ge=0.01, le=0.99)
    max_hold_minutes: int | None = Field(None, ge=1)


class Risk(Strict):
    max_daily_loss_usd: float | None = Field(None, gt=0)
    max_daily_exposure_usd: float | None = Field(None, gt=0)
    max_open_positions: int = Field(ge=1, le=50)
    max_entries_per_market: int = Field(ge=1, le=20)
    min_volume_24h: float | None = Field(None, ge=0, description="Contracts traded in the last 24 hours")
    max_spread: float = Field(ge=0.01, le=0.50)
    max_slippage: float = Field(ge=0.0, le=0.10, description="How far above the signal ask an entry may fill")


class StrategySpec(Strict):
    name: str
    universe: Universe
    entry_match: Literal["all", "any"]
    schedule: Schedule | None = Field(None, description="Null means watch all the time")
    entry: list[PriceLevel | PriceChange | PregamePrice | HalftimeScore] = Field(min_length=1)
    position_usd: float = Field(gt=0, description="Most to spend per position, fees included")
    exit: Exit
    risk: Risk

    @property
    def needs_pregame(self) -> bool:
        return any(c.type == "pregame_price" for c in self.entry)

    @property
    def needs_halftime(self) -> bool:
        return any(c.type == "halftime_score" for c in self.entry)

    @property
    def needs_game(self) -> bool:
        return self.universe.only_before_start or self.needs_pregame or self.needs_halftime

    @model_validator(mode="after")
    def consistent(self) -> StrategySpec:
        ex = self.exit
        if ex.stop_loss_price and ex.take_profit_price and ex.stop_loss_price >= ex.take_profit_price:
            raise ValueError("stop_loss_price must be below take_profit_price")
        if ex.take_profit_price and ex.take_profit_points:
            raise ValueError("use take_profit_price or take_profit_points, not both")
        levels_bind = self.entry_match == "all" or len(self.entry) == 1
        lows = [c.value for c in self.entry if c.type == "price_level" and c.op in ("above", "at_least")]
        highs = [c.value for c in self.entry if c.type == "price_level" and c.op in ("below", "at_most")]
        strict = any(c.type == "price_level" and c.op in ("below", "above") for c in self.entry)
        if (
            levels_bind
            and lows
            and highs
            and (max(lows) > min(highs) or (strict and max(lows) == min(highs)))
        ):
            raise ValueError("entry price levels leave no price that can trigger")
        if levels_bind and highs and ex.stop_loss_price and ex.stop_loss_price >= min(highs):
            raise ValueError("stop_loss_price is not below the entry level, so it would sell right away")
        if levels_bind and highs and ex.take_profit_price and ex.take_profit_price <= min(highs):
            raise ValueError("take_profit_price is not above the entry level")
        if levels_bind and lows and ex.stop_loss_price and ex.stop_loss_price >= max(lows):
            raise ValueError(
                "stop_loss_price is not below the lowest entry price, so it could sell right away"
            )
        if self.universe.starts_within_hours and not self.universe.only_before_start:
            raise ValueError("starts_within_hours needs only_before_start")
        in_game = self.needs_halftime or self.needs_pregame
        if in_game and (self.universe.only_before_start or self.schedule):
            raise ValueError(
                "halftime_score and pregame_price need a game in progress, so they can't be combined "
                "with only_before_start or a schedule"
            )
        cap = self.risk.max_daily_exposure_usd
        if cap and cap < self.position_usd:
            raise ValueError("max_daily_exposure_usd is smaller than one position, so nothing could trade")
        return self

    def describe(self) -> str:
        u, ex, r = self.universe, self.exit, self.risk
        who = u.team or "any team"
        out = [f"{self.name}", f"  Target   Kalshi {u.league} winner, {who}, {u.scope.replace('_', ' ')}"]
        if u.starts_within_hours:
            out.append(f"  Target   games that start in the next {u.starts_within_hours} hours")
        elif u.only_before_start:
            out.append("  Target   games that have not started")
        if self.schedule:
            days = "every day" if len(set(self.schedule.days)) == 7 else ", ".join(self.schedule.days)
            out.append(f"  When     one scan at {self.schedule.time} New York time, {days}")
        for c in self.entry:
            if c.type == "price_level":
                out.append(f"  Enter    when the ask is {c.op.replace('_', ' ')} {c.value:.0%}")
            elif c.type == "pregame_price":
                out.append(
                    f"  Enter    when the price before the game was {c.op.replace('_', ' ')} {c.value:.0%}"
                )
            elif c.type == "halftime_score":
                by = f" by {c.min_margin} or more" if c.min_margin else ""
                out.append(f"  Enter    when the team is {c.team_is}{by} at halftime")
            else:
                way = "up" if c.op == "up_more_than" else "down"
                out.append(
                    f"  Enter    when the midpoint is {way} more than {c.points * 100:g} points in {c.window_minutes} min"
                )
        if len(self.entry) > 1:
            out.append(f"  Enter    when {self.entry_match} of these hold")
        out.append(f"  Size     up to ${self.position_usd:g} per position, fees included")
        if ex.take_profit_price:
            out.append(f"  Exit     take profit when the bid reaches {ex.take_profit_price:.0%}")
        if ex.take_profit_points:
            out.append(f"  Exit     take profit at {ex.take_profit_points * 100:g} points over entry")
        if ex.stop_loss_price:
            out.append(f"  Exit     stop when the bid falls to {ex.stop_loss_price:.0%}")
        if ex.max_hold_minutes:
            out.append(f"  Exit     after {ex.max_hold_minutes} min")
        out.append("  Exit     otherwise hold to settlement")
        out.append(
            f"  Limits   {r.max_open_positions} open, {r.max_entries_per_market} per market, "
            f"spread up to {r.max_spread * 100:g}c, slippage up to {r.max_slippage * 100:g}c"
        )
        if r.min_volume_24h:
            out.append(f"  Limits   at least {r.min_volume_24h:g} contracts traded in 24h")
        if r.max_daily_exposure_usd:
            out.append(f"  Limits   ${r.max_daily_exposure_usd:g} of new positions per day")
        if r.max_daily_loss_usd:
            out.append(f"  Limits   pause after a ${r.max_daily_loss_usd:g} loss in a day")
        return "\n".join(out)
