"""Game times and scores from ESPN's public scoreboard, matched to Kalshi events.

ESPN does not document this endpoint, so every lookup can fail. A strategy that needs a score then does nothing.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

log = logging.getLogger("scores")
BASE = "https://site.api.espn.com/apis/site/v2/sports"
PATH = {"NBA": "basketball/nba", "NFL": "football/nfl"}
# ESPN code -> Kalshi code, where they differ. Checked against every team in both leagues on 2026-12-29.
ALIAS = {
    "NBA": {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"},
    "NFL": {"JAX": "JAC", "WSH": "WAS"},
}


@dataclass(frozen=True)
class Game:
    start: int  # scheduled start
    state: str  # pre, live, halftime, final, off
    scores: dict[str, int]

    def margin(self, team: str) -> int | None:
        """Points ahead. Negative means losing."""
        if team not in self.scores or len(self.scores) != 2:
            return None
        return 2 * self.scores[team] - sum(self.scores.values())


@dataclass(frozen=True)
class History:
    """What a finished game looked like over time. Scores are known at halftime only."""

    start: int
    half_start: int | None
    half_end: int | None
    half_scores: dict[str, int]

    def at(self, ts: int) -> Game:
        if ts < self.start:
            return Game(self.start, "pre", {})
        if self.half_start and self.half_end and self.half_start <= ts < self.half_end:
            return Game(self.start, "halftime", self.half_scores)
        return Game(self.start, "live", {})


def _ts(s: str) -> int:
    return int(datetime.fromisoformat(s).timestamp())


def _teams(league: str, ev: dict) -> dict[str, dict]:
    both = ev["competitions"][0]["competitors"]
    code = [c["team"]["abbreviation"] for c in both]
    return {ALIAS[league].get(a, a): c for a, c in zip(code, both, strict=True)}


def _state(ev: dict) -> str:
    st = ev["status"]
    name, kind = st["type"]["name"], st["type"]["state"]
    if name == "STATUS_HALFTIME" or (name == "STATUS_END_PERIOD" and st.get("period") == 2):
        return "halftime"
    if name in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_SUSPENDED", "STATUS_DELAYED"):
        return "off"
    return {"pre": "pre", "in": "live", "post": "final"}.get(kind, "off")


def event_day(event_ticker: str) -> datetime:
    """KXNFLGAME-27JAN03DENNE is the game on 3 January 2027, New York time."""
    return datetime.strptime(event_ticker.split("-")[1][:7], "%y%b%d")


class Scores:
    def __init__(self, client: httpx.Client | None = None):
        self.http = client or httpx.Client(base_url=BASE, timeout=4)
        self.lock = threading.Lock()
        self.cache: dict[tuple[str, str], tuple[float, list[dict] | None]] = {}

    def _day(self, league: str, day: str) -> list[dict]:
        with self.lock:  # one request per day of games, however many threads ask
            return self._load_day(league, day)

    def _load_day(self, league: str, day: str) -> list[dict]:
        expires, events = self.cache.get((league, day), (0.0, None))
        now = time.time()
        if now < expires:
            if events is None:
                raise ValueError("score feed is down, waiting before the next try")
            return events
        try:
            r = self.http.get(f"/{PATH[league]}/scoreboard", params={"dates": day})
            r.raise_for_status()
        except httpx.HTTPError:
            self.cache[league, day] = (now + 30, None)
            raise
        events = r.json().get("events", [])
        states = [_state(e) for e in events]
        soon = any(s == "pre" and _ts(e["date"]) - now < 600 for s, e in zip(states, events, strict=True))
        if soon or "live" in states or "halftime" in states:
            keep = 15
        else:
            keep = 3600 if events and set(states) == {"final"} else 300
        self.cache[league, day] = (now + keep, events)
        return events

    def _event(self, league: str, event_ticker: str, teams: set[str]) -> dict | None:
        """Match on date and teams. A rescheduled game can move by a day, then both teams have to match."""
        day = event_day(event_ticker)
        for shift in (0, 1, -1):
            for ev in self._day(league, f"{day + timedelta(days=shift):%Y%m%d}"):
                found = set(_teams(league, ev))
                if found == teams or (shift == 0 and teams <= found):
                    return ev
        return None

    def game(self, league: str, event_ticker: str, teams: set[str]) -> Game | None:
        try:
            ev = self._event(league, event_ticker, teams)
            if ev is None:
                log.warning("no score feed match for %s", event_ticker)
                return None
            state = _state(ev)
            scores = {t: int(c.get("score") or 0) for t, c in _teams(league, ev).items()}
            return Game(_ts(ev["date"]), state, {} if state == "pre" else scores)
        except (httpx.HTTPError, KeyError, ValueError) as e:
            log.warning("score feed failed for %s: %s", event_ticker, e)
            return None

    def history(self, league: str, event_ticker: str, teams: set[str], halftime: bool) -> History | None:
        ev = self._event(league, event_ticker, teams)
        if ev is None:
            return None
        start = _ts(ev["date"])
        if not halftime:
            return History(start, None, None, {})
        r = self.http.get(f"/{PATH[league]}/summary", params={"event": ev["id"]})
        r.raise_for_status()
        d = r.json()
        plays = d.get("plays") or [p for dr in d.get("drives", {}).get("previous", []) for p in dr["plays"]]
        first = [_ts(p["wallclock"]) for p in plays if p.get("wallclock") and p["period"]["number"] <= 2]
        second = [_ts(p["wallclock"]) for p in plays if p.get("wallclock") and p["period"]["number"] == 3]
        half = {
            t: int(sum(x["value"] for x in c.get("linescores", [])[:2]))
            for t, c in _teams(league, ev).items()
        }
        if not first or not second:
            return History(start, None, None, {})
        return History(start, max(first), min(second), half)
