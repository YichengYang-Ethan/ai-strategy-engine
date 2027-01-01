"""The strategy spec: everything the engine is allowed to do, in one typed object.

The language model fills this in. Validation here is the only gate between its output and the engine.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .market import League, Venue

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Universe(Strict):
    venue: Venue
    league: League
    team: str | None = Field(None, description="Team code such as LAL. Null means every team.")
    scope: Literal["next_game", "every_game"]
    only_before_start: bool = Field(False, description="Enter only games that have not started")
    only_after_start: bool = Field(False, description="Enter only while the game is being played")
    starts_within_hours: int | None = Field(None, ge=1, le=336, description="Needs only_before_start")


class Op(StrEnum):
    BELOW = "below"
    ABOVE = "above"
    AT_LEAST = "at_least"
    AT_MOST = "at_most"


class Match(StrEnum):
    ALL = "all"
    ANY = "any"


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
    """The contract's midpoint a minute before the scheduled start. Only known once the game has started."""

    type: Literal["pregame_price"]
    op: Op
    value: float = Field(ge=0.01, le=0.99)


class HalftimeScore(Strict):
    """True only during halftime, for the team the contract is about."""

    type: Literal["halftime_score"]
    team_is: Literal["losing", "winning", "tied"]
    min_margin: int | None = Field(None, ge=1, le=60, description="Losing or winning by at least this much")


class Schedule(Strict):
    """Look for entries once per market at this time. Exits are still checked all day."""

    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="24-hour clock, New York time")
    days: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]] = Field(min_length=1)


Condition = PriceLevel | PriceChange | PregamePrice | HalftimeScore


class Exit(Strict):
    take_profit_price: float | None = Field(None, ge=0.01, le=0.99)
    take_profit_points: float | None = Field(None, ge=0.01, le=0.98, description="Gain over the entry price")
    stop_loss_price: float | None = Field(None, ge=0.01, le=0.99)
    stop_loss_points: float | None = Field(None, ge=0.01, le=0.98, description="Loss under the entry price")
    max_hold_minutes: int | None = Field(None, ge=1)


class Risk(Strict):
    max_daily_loss_usd: float | None = Field(None, gt=0)
    max_daily_exposure_usd: float | None = Field(None, gt=0)
    max_open_positions: int = Field(ge=1, le=50)
    max_entries_per_market: int = Field(ge=1, le=20)
    one_team_per_game: bool = Field(
        False,
        description="Don't buy a team while holding its opponent. False for rules approved before this existed",
    )
    min_volume_24h: float | None = Field(None, ge=0, description="24h volume in the venue's own unit")
    max_spread: float = Field(ge=0.01, le=0.50)
    max_slippage: float = Field(ge=0.0, le=0.10, description="How far above the signal ask an entry may fill")


class StrategySpec(Strict):
    name: str
    universe: Universe
    entry_match: Match
    schedule: Schedule | None = Field(None, description="Null means watch all the time")
    entry: list[Condition] = Field(min_length=1)
    position_usd: float = Field(gt=0, description="Most to spend per position, fees included")
    exit: Exit
    risk: Risk

    @property
    def levels_bind(self) -> bool:
        """Whether every entry has to satisfy the price levels."""
        return self.entry_match is Match.ALL or len(self.entry) == 1

    @property
    def entry_floors(self) -> list[float]:
        return [c.value for c in self.entry if isinstance(c, PriceLevel) and c.op in (Op.ABOVE, Op.AT_LEAST)]

    @property
    def entry_ceilings(self) -> list[float]:
        return [c.value for c in self.entry if isinstance(c, PriceLevel) and c.op in (Op.BELOW, Op.AT_MOST)]

    @property
    def needs_pregame(self) -> bool:
        return any(isinstance(c, PregamePrice) for c in self.entry)

    @property
    def needs_halftime(self) -> bool:
        return any(isinstance(c, HalftimeScore) for c in self.entry)

    @property
    def needs_game(self) -> bool:
        u = self.universe
        return u.only_before_start or u.only_after_start or self.needs_pregame or self.needs_halftime

    @model_validator(mode="after")
    def consistent(self) -> StrategySpec:
        ex = self.exit
        if ex.stop_loss_price and ex.take_profit_price and ex.stop_loss_price >= ex.take_profit_price:
            raise ValueError("stop_loss_price must be below take_profit_price")
        if ex.take_profit_price and ex.take_profit_points:
            raise ValueError("use take_profit_price or take_profit_points, not both")
        if ex.stop_loss_price and ex.stop_loss_points:
            raise ValueError("use stop_loss_price or stop_loss_points, not both")
        levels_bind, lows, highs = self.levels_bind, self.entry_floors, self.entry_ceilings
        strict = any(isinstance(c, PriceLevel) and c.op in (Op.BELOW, Op.ABOVE) for c in self.entry)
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
        if self.universe.only_before_start and self.universe.only_after_start:
            raise ValueError("use only_before_start or only_after_start, not both")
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
