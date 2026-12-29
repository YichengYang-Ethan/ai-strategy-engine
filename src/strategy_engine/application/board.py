"""Upcoming and running games with both venues' prices side by side. For looking only, no strategy uses it."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..domain.calendar import NEW_YORK
from ..domain.game import Game, GameState
from ..domain.market import League, Market, Quote, Venue
from ..ports import Clock, MarketData, ScoreFeed, SourceUnavailable

KEEP = 15  # seconds one board is shown before it is read again
MAX_GAMES = 10  # per league


@dataclass(slots=True)
class BoardGame:
    league: League
    market: Market  # either side, on either venue
    game: Game | None
    names: dict[str, str] = field(default_factory=dict)  # team code -> name
    quotes: dict[tuple[Venue, str], Quote] = field(default_factory=dict)  # (venue, team code) -> quote


@dataclass(frozen=True, slots=True)
class BoardView:
    ts: int
    games: list[BoardGame]
    missing: list[Venue]  # venues that did not answer


class Board:
    def __init__(self, venues: Mapping[Venue, MarketData], scores: ScoreFeed, clock: Clock):
        self._venues, self._scores, self._clock = venues, scores, clock
        self._lock, self._last = threading.Lock(), BoardView(0, [], [])

    def view(self) -> BoardView:
        with self._lock:  # one read however many pages ask
            if self._clock() - self._last.ts >= KEEP:
                self._last = self._read()
            return self._last

    def _read(self) -> BoardView:
        now = self._clock()
        pairs = [(v, lg) for v in self._venues for lg in League]
        with ThreadPoolExecutor(len(pairs)) as pool:
            answers = list(pool.map(self._quotes, pairs))
        games: dict[tuple[League, str, frozenset[str]], BoardGame] = {}
        for quotes in answers:
            for q in quotes or []:
                m = q.market
                g = games.setdefault((m.league, str(m.game_day), m.teams), BoardGame(m.league, m, None))
                g.names.setdefault(m.team, m.team_name)
                g.quotes[m.venue, m.team] = q
        today = datetime.fromtimestamp(now, NEW_YORK).date()
        near = [g for g in games.values() if g.market.game_day >= today - timedelta(days=1)]
        near.sort(key=lambda g: g.market.game_day)
        shown = []
        for league in League:
            left = MAX_GAMES
            for g in (g for g in near if g.league is league):
                g.game = self._scores.game(g.market)
                if g.game is None or g.game.state is not GameState.FINAL:
                    shown.append(g)
                    left -= 1
                if not left:
                    break
        shown.sort(key=lambda g: (g.market.game_day, g.game.start if g.game else 0))
        missing = [v for (v, _), quotes in zip(pairs, answers, strict=True) if quotes is None]
        return BoardView(now, shown, list(dict.fromkeys(missing)))

    def _quotes(self, pair: tuple[Venue, League]) -> list[Quote] | None:
        try:
            return self._venues[pair[0]].open_quotes(pair[1])
        except SourceUnavailable:
            return None
