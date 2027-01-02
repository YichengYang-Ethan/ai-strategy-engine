"""One HTTP client for every source: paced, retried, and with one kind of error."""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any

import httpx

from ..ports import SourceUnavailable
from .pace import Pace

RETRY_ON = {429, 500, 502, 503, 504}
LONGEST_WAIT = 8.0  # seconds between two tries


class JsonClient:
    def __init__(
        self,
        base_url: str,
        per_second: float,
        *,
        timeout: float = 10,
        attempts: int = 8,
        transport: httpx.BaseTransport | None = None,
        pace: Pace | None = None,
    ):
        self._http = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)
        self._gap, self._attempts = 1 / per_second, attempts
        self._pace = pace or Pace()

    def get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        problem, wait = "", 0.0
        for attempt in range(self._attempts):
            time.sleep(max(0.0, self._pace.turn(self._gap)))
            try:
                r = self._http.get(path, params=dict(params or {}))
            except httpx.TransportError as e:
                problem, wait = type(e).__name__, 0.0
            else:
                if r.is_success:
                    return r.json()
                problem, wait = f"HTTP {r.status_code}", _retry_after(r)
                if r.status_code not in RETRY_ON:
                    break
            if attempt + 1 < self._attempts:
                self._pace.back_off(max(wait, min(0.5 * 2**attempt, LONGEST_WAIT)))
        raise SourceUnavailable(f"{self._http.base_url.host}{path}: {problem}")


def _retry_after(r: httpx.Response) -> float:
    """Seconds the server asked for. Capped, so one odd header can't stall the worker."""
    asked = r.headers.get("Retry-After", "")
    return min(float(asked), 30.0) if asked.isdigit() else 0.0
