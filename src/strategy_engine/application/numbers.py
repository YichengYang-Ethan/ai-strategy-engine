"""Compare the numbers in a draft with the numbers the user typed.

A model can write 0.99 where the user said 90. Such a draft is valid, so nothing else would notice.
A number that doesn't match isn't always wrong: "halve it" and "8am Central" are worked out. So this only finds
what deserves a second look.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from ..domain.strategy import HalftimeScore, PregamePrice, PriceChange, PriceLevel, StrategySpec

WORDS = dict(
    zip(
        [
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "fifteen",
            "twenty",
            "thirty",
            "forty",
            "fifty",
            "sixty",
            "seventy",
            "eighty",
            "ninety",
            "hundred",
        ],
        [*range(1, 13), 15, 20, 30, 40, 50, 60, 70, 80, 90, 100],
        strict=True,
    )
)
STATED = {
    "entry above": 50,
    "entry below": 50,
    "minimum volume": 1000,
}  # what the prompt uses for favorite and illiquid


def second_look(spec: StrategySpec, current: StrategySpec | None, said: Iterable[str]) -> str:
    """Why the draft should be checked again. Empty when every number is accounted for."""
    messages = list(said)
    typed = {n for text in messages for n in numbers(text)}
    asked = {n for text in (messages[-1:] if current else messages) for n in numbers(text, words=False)}
    before = set(_numbers(current)) if current else set()
    known = {value for _, value in before}
    draft = list(_numbers(spec))
    limits = {spec.risk.max_open_positions, spec.risk.max_entries_per_market, spec.risk.max_spread * 100}
    used = {value for _, value in draft} | {round(x, 4) for x in limits}

    strange = [
        f"{name} is {value:g}"
        for name, value in draft
        if value not in typed and (name, value) not in before and STATED.get(name) != value
    ]
    if spec.schedule:
        hour, minute = (float(x) for x in spec.schedule.time.split(":"))
        used |= {hour, hour - 12, minute}
    missing = [f"{n:g}" for n in sorted(asked - used - known)]
    out = []
    if strange:
        out.append(f"the user never typed these: {', '.join(strange)}")
    if missing:
        out.append(f"the user typed these and the spec doesn't have them: {', '.join(missing)}")
    return ". ".join(out)


def numbers(text: str, words: bool = True) -> set[float]:
    """Every number in the text. 0.45 counts as 45, since prices are typed both ways."""
    found = {float(x.replace(",", "")) for x in re.findall(r"\d+(?:,\d{3})+|\d*\.\d+|\d+", text)}
    found = {round(x * 100, 4) if 0 < x < 1 else x for x in found}
    if words:
        found |= {float(WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in WORDS}
    return found


def _numbers(spec: StrategySpec) -> Iterator[tuple[str, float]]:
    """What a user would type for each number: prices and points in cents, the rest as it is."""
    for c in spec.entry:
        match c:
            case PriceChange():
                yield "move in points", _cents(c.points)
                yield "window in minutes", c.window_minutes
            case HalftimeScore():
                if c.min_margin and c.min_margin > 1:
                    yield "halftime margin", c.min_margin
            case PriceLevel() | PregamePrice():
                side = "above" if c.op in ("above", "at_least") else "below"
                yield f"entry {side}", _cents(c.value)
    x, r = spec.exit, spec.risk
    prices: dict[str, Any] = {
        "take profit": x.take_profit_price,
        "take profit in points": x.take_profit_points,
        "stop": x.stop_loss_price,
        "stop in points": x.stop_loss_points,
    }
    yield from ((name, _cents(v)) for name, v in prices.items() if v)
    plain: dict[str, Any] = {
        "position size": spec.position_usd,
        "time limit in minutes": x.max_hold_minutes,
        "daily loss": r.max_daily_loss_usd,
        "daily exposure": r.max_daily_exposure_usd,
        "hours to the start": spec.universe.starts_within_hours,
        "minimum volume": r.min_volume_24h,
    }
    yield from ((name, float(v)) for name, v in plain.items() if v)


def _cents(x: float) -> float:
    return round(x * 100, 4)
