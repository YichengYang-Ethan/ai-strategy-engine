"""The spending permit of an account, kept in a file so that removing it stops new orders at once."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from ..domain.account import Permit


def read(path: Path) -> Permit | None:
    """None when there is no permit. A damaged file counts as none."""
    try:
        d = json.loads(path.read_text())
        return Permit(Decimal(d["per_order"]), Decimal(d["per_day"]), int(d["until"]))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
        return None


def write(path: Path, p: Permit) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"per_order": str(p.per_order), "per_day": str(p.per_day), "until": p.until}))


def remove(path: Path) -> None:
    path.unlink(missing_ok=True)
