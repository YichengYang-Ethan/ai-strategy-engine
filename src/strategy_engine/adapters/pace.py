"""When the next request may go out. A venue counts requests per address, so every process here shares one pace."""

from __future__ import annotations

import fcntl
import os
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

STALE = 120.0  # seconds. Nobody waits this long, so a time further ahead was left from before a reboot


class Pace:
    """For one process. Every thread that asks gets its own turn."""

    def __init__(self) -> None:
        self._next_at, self._lock = 0.0, threading.Lock()

    def turn(self, gap: float) -> float:
        """Books the next free moment and returns how long to wait for it."""
        now = time.monotonic()
        return self._change(lambda next_at: max(now, next_at) + gap) - gap - now

    def back_off(self, seconds: float) -> None:
        """Everybody waits, not only the one that was refused."""
        until = time.monotonic() + seconds
        self._change(lambda next_at: max(next_at, until))

    def _change(self, new: Callable[[float], float]) -> float:
        with self._lock:
            self._next_at = new(self._next_at)
            return self._next_at


class SharedPace(Pace):
    """For every process of this user on this machine: the worker, the page, and a test that runs beside them."""

    def __init__(self, name: str, folder: Path | None = None) -> None:
        folder = folder or Path(tempfile.gettempdir(), f"ai-strategy-engine-{os.getuid()}")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._file = folder / f"{name}.pace"
        self._file.touch(mode=0o600)

    def _change(self, new: Callable[[float], float]) -> float:
        with self._file.open("r+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)  # held for microseconds. The waiting happens outside
            try:
                saved = float(f.read())
            except ValueError:  # empty the first time
                saved = 0.0
            value = new(saved if saved < time.monotonic() + STALE else 0.0)
            f.seek(0)
            f.write(f"{value:.6f}")
            f.truncate()
            return value
