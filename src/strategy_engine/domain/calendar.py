"""Trading days and scan times, in New York time."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .strategy import WEEKDAYS, Schedule

NEW_YORK = ZoneInfo("America/New_York")
SCAN_WINDOW = 30 * 60  # a scan that could not run within this long is skipped for the day


def trading_day(ts: int) -> str:
    return datetime.fromtimestamp(ts, NEW_YORK).date().isoformat()


def seconds_since_scan(s: Schedule, ts: int) -> int | None:
    """Negative while today's scan is still ahead. None on a day without one."""
    t = datetime.fromtimestamp(ts, NEW_YORK)
    if WEEKDAYS[t.weekday()] not in s.days:
        return None
    h, m = map(int, s.time.split(":"))
    return (t.hour - h) * 3600 + (t.minute - m) * 60 + t.second


def scan_is_due(s: Schedule, ts: int) -> bool:
    late = seconds_since_scan(s, ts)
    return late is not None and 0 <= late < SCAN_WINDOW
