"""Current quotes with everything a rule can look at: price, volume, game state, pre-game price."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import replace
from decimal import Decimal

from ..domain.game import Game, GameState
from ..domain.market import League, Quote, last_mid
from ..domain.strategy import StrategySpec, Universe
from ..ports import MarketData, ScoreFeed

log = logging.getLogger(__name__)
PREGAME_LOOKBACK = 6 * 3600
RETRY_PREGAME = 300


def select(quotes: Iterable[Quote], u: Universe, pinned_event: str | None = None) -> list[Quote]:
    """Markets a strategy may look at, soonest game first. next_game stays on the game chosen at activation."""
    found = [q for q in quotes if not u.team or q.market.team == u.team]
    found.sort(key=lambda q: (q.market.game_day, q.game.start if q.game else 0, q.market.id))
    if pinned_event:
        return [q for q in found if q.market.event_id == pinned_event]
    if u.scope == "next_game" and found:
        return [q for q in found if q.market.event_id == found[0].market.event_id]
    return found


class Snapshots:
    def __init__(self, venue: MarketData, scores: ScoreFeed):
        self._venue, self._scores = venue, scores
        self._states: dict[str, GameState] = {}
        self._pregame: dict[str, tuple[int, Decimal | None]] = {}  # market -> (try again at, price)

    def take(
        self, league: League, specs: Sequence[StrategySpec], also: Iterable[str], now: int
    ) -> list[Quote]:
        """Every open market, plus `also`: held markets that may have left the open list to settle.

        A held market that can't be read is left out, so the others still get their exits.
        """
        quotes = self._venue.open_quotes(league)
        listed = {q.market.id for q in quotes}
        for m in dict.fromkeys(also):
            if m not in listed:
                try:
                    quotes.append(self._venue.quote(league, m))
                except Exception as e:
                    log.warning("no quote for held market %s: %r", m, e)
        quotes = [replace(q, ts=now) for q in quotes]
        if not any(s.needs_game for s in specs):
            return quotes
        games: dict[str, Game | None] = {}
        for q in quotes:
            if q.market.event_id not in games:
                games[q.market.event_id] = self._scores.game(q.market)
                self._note_state(q.market.event_id, games[q.market.event_id])
        want_pregame = any(s.needs_pregame for s in specs)
        out = []
        for q in quotes:
            game = games[q.market.event_id]
            before = self._pregame_price(q, game) if want_pregame and game else None
            out.append(replace(q, game=game, pregame=before))
        return out

    def _note_state(self, event_id: str, game: Game | None) -> None:
        """One log line when a game starts, reaches halftime, resumes or ends."""
        if game and self._states.get(event_id) is not game.state:
            before = self._states.get(event_id)
            self._states[event_id] = game.state
            if before or game.state is not GameState.PRE:
                log.info("%s: %s -> %s %s", event_id, before or "first seen", game.state, game.scores)

    def _pregame_price(self, q: Quote, game: Game) -> Decimal | None:
        """Read back from the venue's history, so a worker that started mid-game still knows it."""
        if game.state not in (GameState.LIVE, GameState.HALFTIME) or q.ts < game.start + 120:
            return None
        retry_at, price = self._pregame.get(q.market.id, (0, None))
        if price is None and q.ts >= retry_at:
            bars = self._venue.history(q.market, game.start - PREGAME_LOOKBACK, game.start)
            price = last_mid(bars, game.start - 60)
            self._pregame[q.market.id] = (q.ts + RETRY_PREGAME, price)
        return price
