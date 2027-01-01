"""Start times and scores from ESPN's public scoreboard.

ESPN does not document this endpoint. Every lookup can fail, and then it answers None.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from ..domain.game import Game, GameHistory, GameState
from ..domain.market import League, Market
from ..ports import SourceUnavailable
from .http import JsonClient

log = logging.getLogger(__name__)
BASE = "https://site.api.espn.com/apis/site/v2/sports"
PATH = {League.NBA: "basketball/nba", League.NFL: "football/nfl"}
# ESPN code -> the code used everywhere else, where they differ.
ALIAS = {
    League.NBA: {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"},
    League.NFL: {"JAX": "JAC", "WSH": "WAS"},
}
OFF = {"STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_SUSPENDED", "STATUS_DELAYED"}
KEEP_LIVE, KEEP_IDLE, KEEP_FINAL, KEEP_FAILED = 15, 300, 3600, 30  # seconds

Raw = dict[str, Any]


def _ts(s: str) -> int:
    return int(datetime.fromisoformat(s).timestamp())


def _sides(league: League, event: Raw) -> dict[str, Raw]:
    out = {}
    for c in event["competitions"][0]["competitors"]:
        code = c["team"]["abbreviation"]
        out[ALIAS[league].get(code, code)] = c
    return out


def _state(event: Raw) -> GameState:
    status = event["status"]
    name = status["type"]["name"]
    if name == "STATUS_HALFTIME" or (name == "STATUS_END_PERIOD" and status.get("period") == 2):
        return GameState.HALFTIME
    if name in OFF:
        return GameState.OFF
    kinds = {"pre": GameState.PRE, "in": GameState.LIVE, "post": GameState.FINAL}
    return kinds.get(status["type"]["state"], GameState.OFF)


class _CoolingDown(SourceUnavailable):
    """Not asked again yet, because it failed a moment ago."""


class Espn:
    def __init__(self, http: JsonClient | None = None):
        # A live score is asked for again in a few seconds, so don't wait for it. A test asks once about a finished
        # game, and one slow answer must not lose the whole test.
        self._live = http or JsonClient(BASE, per_second=5, timeout=4, attempts=1)
        self._past = http or JsonClient(BASE, per_second=5, attempts=4)
        self._lock = threading.Lock()
        self._days: dict[tuple[League, str], tuple[float, list[Raw] | None]] = {}

    def game(self, market: Market) -> Game | None:
        try:
            event = self._find(market, live=True)
            if event is None:
                log.warning("no score feed match for %s", market.event_id)
                return None
            state = _state(event)
            scores = {t: int(c.get("score") or 0) for t, c in _sides(market.league, event).items()}
            return Game(_ts(event["date"]), state, {} if state is GameState.PRE else scores)
        except _CoolingDown:
            return None  # the failure itself was logged
        except (SourceUnavailable, KeyError, ValueError) as e:
            log.warning("score feed failed for %s: %s", market.event_id, e)
            return None

    def history(self, market: Market, halftime: bool) -> GameHistory | None:
        event = self._find(market, live=False)
        if event is None:
            return None
        start = _ts(event["date"])
        if not halftime:
            return GameHistory(start)
        d = self._past.get(f"/{PATH[market.league]}/summary", {"event": event["id"]})
        plays = d.get("plays") or [p for dr in d.get("drives", {}).get("previous", []) for p in dr["plays"]]
        timed = [(p["period"]["number"], _ts(p["wallclock"])) for p in plays if p.get("wallclock")]
        first = [t for period, t in timed if period <= 2]
        second = [t for period, t in timed if period == 3]
        if not first or not second:
            return GameHistory(start)
        scores = {
            t: int(sum(x["value"] for x in c.get("linescores", [])[:2]))
            for t, c in _sides(market.league, event).items()
        }
        return GameHistory(start, max(first), min(second), scores)

    def _find(self, market: Market, live: bool) -> Raw | None:
        """Match on day and teams. A rescheduled game can move by a day."""
        for shift in (0, 1, -1):
            for event in self._day(market.league, f"{market.game_day + timedelta(days=shift):%Y%m%d}", live):
                if set(_sides(market.league, event)) == market.teams:
                    return event
        return None

    def _day(self, league: League, day: str, live: bool) -> list[Raw]:
        with self._lock:  # one request per day of games, however many threads ask
            now = time.time()
            expires, events = self._days.get((league, day), (0.0, None))
            if now < expires and events is not None:
                return events
            if now < expires and live:
                raise _CoolingDown("score feed failed a moment ago")
            try:
                answer = (self._live if live else self._past).get(
                    f"/{PATH[league]}/scoreboard", {"dates": day}
                )
            except SourceUnavailable:
                self._days[league, day] = (now + KEEP_FAILED, None)
                raise
            fresh: list[Raw] = answer.get("events", [])
            self._days[league, day] = (now + _keep_for(fresh, now), fresh)
            return fresh


def _keep_for(events: list[Raw], now: float) -> int:
    states = {_state(e) for e in events}
    starting = any(_state(e) is GameState.PRE and _ts(e["date"]) - now < 600 for e in events)
    if starting or states & {GameState.LIVE, GameState.HALFTIME}:
        return KEEP_LIVE
    return KEEP_FINAL if states == {GameState.FINAL} else KEEP_IDLE
