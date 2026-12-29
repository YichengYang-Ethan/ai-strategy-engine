"""What a strategy may know about the game itself."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class GameState(StrEnum):
    PRE = "pre"
    LIVE = "live"
    HALFTIME = "halftime"
    FINAL = "final"
    OFF = "off"  # postponed, cancelled, suspended or delayed


@dataclass(frozen=True, slots=True)
class Game:
    start: int  # scheduled start
    state: GameState
    scores: dict[str, int]

    def margin(self, team: str) -> int | None:
        """Points ahead. Negative means losing."""
        if team not in self.scores or len(self.scores) != 2:
            return None
        return 2 * self.scores[team] - sum(self.scores.values())


@dataclass(frozen=True, slots=True)
class GameHistory:
    """What a finished game looked like over time. Scores are known at halftime only."""

    start: int
    half_start: int | None = None
    half_end: int | None = None
    half_scores: dict[str, int] | None = None

    @property
    def has_halftime(self) -> bool:
        return None not in (self.half_start, self.half_end, self.half_scores)

    def at(self, ts: int) -> Game:
        if ts < self.start:
            return Game(self.start, GameState.PRE, {})
        if self.half_start and self.half_end and self.half_scores and self.half_start <= ts < self.half_end:
            return Game(self.start, GameState.HALFTIME, self.half_scores)
        return Game(self.start, GameState.LIVE, {})
