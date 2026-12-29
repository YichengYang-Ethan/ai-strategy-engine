"""Current quotes with everything a rule can look at: price, volume, game state, pre-game price."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from .broker import Quote
from .kalshi import Kalshi, _price, quote, team_of
from .scores import Game, Scores
from .spec import StrategySpec

D = Decimal


def last_mid(candles: list[dict], at: int) -> D | None:
    """Midpoint of the last two-sided minute quote at or before a time."""
    for c in reversed(candles):
        bid, ask = _price(c["yes_bid"]["close_dollars"]), _price(c["yes_ask"]["close_dollars"])
        if c["end_period_ts"] <= at and bid is not None and ask is not None:
            return (bid + ask) / 2
    return None


def event_teams(markets: list[dict]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for m in markets:
        out.setdefault(m["event_ticker"], set()).add(team_of(m))
    return out


class Feed:
    def __init__(self, kalshi: Kalshi, scores: Scores | None = None):
        self.k, self.scores = kalshi, scores or Scores()
        self.pregame: dict[str, tuple[int, D | None]] = {}  # ticker -> (try again at, price)

    def quotes(
        self, league: str, specs: list[StrategySpec], markets: dict[str, dict], now: int
    ) -> dict[str, Quote]:
        out = {t: quote(m, now) for t, m in markets.items()}
        if not any(s.needs_game for s in specs):
            return out
        games = {
            e: self.scores.game(league, e, teams) for e, teams in event_teams(list(markets.values())).items()
        }
        want_pregame = any(s.needs_pregame for s in specs)
        for t, q in out.items():
            g = games[q.event]
            pre = self._pregame(league, t, g, now) if want_pregame and g else None
            out[t] = replace(q, game=g, pregame=pre)
        return out

    def _pregame(self, league: str, ticker: str, g: Game, now: int) -> D | None:
        """Read back from Kalshi's own history, so a worker that started mid-game still knows it."""
        if g.state not in ("live", "halftime") or now < g.start + 120:
            return None
        retry, price = self.pregame.get(ticker, (0, None))
        if price is None and now >= retry:
            price = last_mid(self.k.candles(league, ticker, g.start - 6 * 3600, g.start), g.start)
            self.pregame[ticker] = (now + 300, price)
        return price
