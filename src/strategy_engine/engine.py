"""Rules only. The same step() runs in the backtest and in the live worker."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

from .broker import Book, Fill, Quote, buy, sell
from .kalshi import code
from .spec import DAYS, Schedule, StrategySpec
from .store import DAY_ZONE, Store, day

D = Decimal
SCAN_WINDOW = 30 * 60  # a scan that could not run within this long is skipped for the day
BookFn = Callable[[Quote], Book | None]


def dec(x: float) -> D:
    return D(str(x))


def compare(x: D, op: str, value: D) -> bool:
    return {"below": x < value, "above": x > value, "at_least": x >= value, "at_most": x <= value}[op]


def since_scan(s: Schedule, ts: int) -> int | None:
    """Seconds since today's scan time, or None on a day without a scan. Negative means it is still ahead."""
    t = datetime.fromtimestamp(ts, DAY_ZONE)
    if DAYS[t.weekday()] not in s.days:
        return None
    h, m = map(int, s.time.split(":"))
    return (t.hour - h) * 3600 + (t.minute - m) * 60 + t.second


class Engine:
    def __init__(self, store: Store, book_for: BookFn, fee_multiplier: D = D(1)):
        self.store = store
        self.book_for = book_for
        self.mult = fee_multiplier
        self.mids: dict[str, deque[tuple[int, D]]] = defaultdict(deque)
        self.bids: dict[str, D] = {}

    def observe(self, q: Quote) -> None:
        """Keep recent midpoints. Call once per quote, before stepping strategies."""
        if q.bid is None or q.ask is None:
            return
        self.bids[q.ticker] = q.bid
        h = self.mids[q.ticker]
        if not h or q.ts > h[-1][0]:
            h.append((q.ts, (q.bid + q.ask) / 2))
        while h and h[0][0] < q.ts - 4 * 3600 - 120:
            h.popleft()

    def step(self, sid: int, version: int, spec: StrategySpec, q: Quote, entries_on: bool) -> None:
        pos = self.store.open_position(sid, q.ticker)
        if q.settled_at is not None:
            if pos:
                fill = Fill(pos["qty"], pos["qty"] * q.settled_at, D(0))
                self.store.record_exit(pos, fill, q.ts, f"settled at {q.settled_at}")
            return
        if not q.tradable:
            return
        if pos:
            why = self._exit_reason(self.store.spec(sid, pos["version"]), pos, q)
            if why and (book := self.book_for(q)) and (fill := sell(book, pos["qty"], self.mult)):
                self.store.record_exit(pos, fill, q.ts, why)
            return
        if not entries_on or self._loss_stop(sid, spec, q.ts) or not self._time_to_look(sid, spec, q):
            return
        if (why := self._entry_reason(spec, q)) and self._risk_ok(sid, spec, q):
            limit = q.ask + dec(spec.risk.max_slippage)
            tops = [
                dec(c.value) for c in spec.entry if c.type == "price_level" and c.op in ("below", "at_most")
            ]
            if spec.entry_match == "all" or len(spec.entry) == 1:
                limit = min([limit, *tops])
            if (book := self.book_for(q)) and (fill := buy(book, dec(spec.position_usd), limit, self.mult)):
                self.store.record_entry(sid, version, q.ticker, q.event, fill, q.ts, why)
        if spec.schedule:
            self.store.claim_scan(sid, q.ts, q.ticker)

    def _loss_stop(self, sid: int, spec: StrategySpec, now: int) -> bool:
        cap = spec.risk.max_daily_loss_usd
        if not cap or self.loss_today(sid, now) > -dec(cap):
            return False
        self.store.set_status(sid, "paused", now, f"daily loss reached ${cap:g}")
        return True

    def _time_to_look(self, sid: int, spec: StrategySpec, q: Quote) -> bool:
        u = spec.universe
        if u.only_before_start:
            if q.game is None or q.game.state != "pre" or q.ts >= q.game.start:
                return False
            if u.starts_within_hours and q.game.start - q.ts > u.starts_within_hours * 3600:
                return False
        if not spec.schedule:
            return True
        late = since_scan(spec.schedule, q.ts)
        return late is not None and 0 <= late < SCAN_WINDOW and not self.store.scanned(sid, q.ts, q.ticker)

    def loss_today(self, sid: int, now: int) -> D:
        """Realized today plus open positions marked at the bid. Negative is a loss."""
        total = self.store.realized_today(sid, now)
        for p in self.store.positions(sid, open_only=True):
            if (bid := self.bids.get(p["ticker"])) is not None:
                total += D(p["proceeds"]) + p["qty"] * bid - D(p["cost"])
        return total

    def _entry_reason(self, spec: StrategySpec, q: Quote) -> str | None:
        if q.bid is None or q.ask is None:
            return None
        hits = [self._condition(c, q) for c in spec.entry]
        if not (all(hits) if spec.entry_match == "all" else any(hits)):
            return None
        return ", ".join(h for h in hits if h)

    def _condition(self, c, q: Quote) -> str | None:
        if c.type == "price_level":
            hit = compare(q.ask, c.op, dec(c.value))
            return f"ask {q.ask:.2f} {c.op.replace('_', ' ')} {c.value:.2f}" if hit else None
        if c.type == "pregame_price":
            if q.pregame is None or not compare(q.pregame, c.op, dec(c.value)):
                return None
            return f"pre-game price {q.pregame:.3f} {c.op.replace('_', ' ')} {c.value:.2f}"
        if c.type == "halftime_score":
            if q.game is None or q.game.state != "halftime" or (m := q.game.margin(code(q.ticker))) is None:
                return None
            if c.team_is == "tied":
                return "tied at halftime" if m == 0 else None
            lead = m if c.team_is == "winning" else -m
            return f"{c.team_is} by {lead} at halftime" if lead >= (c.min_margin or 1) else None
        move = self._move(q.ticker, q.ts, c.window_minutes * 60)
        if move is None or (move if c.op == "up_more_than" else -move) <= dec(c.points):
            return None
        return f"midpoint moved {move * 100:+.1f} points in {c.window_minutes} min"

    def _move(self, ticker: str, now: int, window: int) -> D | None:
        """Needs a quote from about one window ago, so a gap in the data can't look like a move."""
        h = self.mids[ticker]
        old = [m for t, m in h if now - window - 90 <= t <= now - window]
        return h[-1][1] - old[-1] if old else None

    def _exit_reason(self, spec: StrategySpec, pos, q: Quote) -> str | None:
        ex = spec.exit
        if q.bid is not None:
            if ex.stop_loss_price and q.bid <= dec(ex.stop_loss_price):
                return f"stop: bid {q.bid:.2f} at or below {ex.stop_loss_price:.2f}"
            if ex.take_profit_price and q.bid >= dec(ex.take_profit_price):
                return f"take profit: bid {q.bid:.2f} at or above {ex.take_profit_price:.2f}"
            if ex.take_profit_points and q.bid >= D(pos["entry_price"]) + dec(ex.take_profit_points):
                return f"take profit: bid {q.bid:.2f} is {ex.take_profit_points * 100:g} points over entry"
        if ex.max_hold_minutes and q.ts - pos["opened"] >= ex.max_hold_minutes * 60:
            return f"held {ex.max_hold_minutes} min"
        return None

    def _risk_ok(self, sid: int, spec: StrategySpec, q: Quote) -> bool:
        r = spec.risk
        if q.ask - q.bid > dec(r.max_spread):
            return False
        if r.min_volume_24h and (q.volume_24h is None or q.volume_24h < dec(r.min_volume_24h)):
            return False
        mine = self.store.positions(sid)
        if sum(1 for p in mine if p["closed"] is None) >= r.max_open_positions:
            return False
        if sum(1 for p in mine if p["ticker"] == q.ticker) >= r.max_entries_per_market:
            return False
        if spec.schedule and any(p["ticker"] == q.ticker and day(p["opened"]) == day(q.ts) for p in mine):
            return False
        if r.max_daily_exposure_usd:
            if self.store.spent_today(sid, q.ts) + dec(spec.position_usd) > dec(r.max_daily_exposure_usd):
                return False
        return True
