"""Applies the rules to one quote at a time. The same step() runs in the backtest and in the live worker."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Callable
from decimal import Decimal
from enum import StrEnum

from ..domain.calendar import trading_day
from ..domain.fills import Fill, buy, sell
from ..domain.market import Book, Quote
from ..domain.records import Position, StrategyStatus
from ..domain.rules import dec, entry_reason, exit_reason, highest_entry_price, is_time_to_look
from ..domain.strategy import StrategySpec
from ..ports import StrategyStore

D = Decimal
BookFor = Callable[[Quote], Book | None]
KEEP_MIDS = 4 * 3600 + 120  # the longest price_change window, plus slack
WINDOW_SLACK = 90  # how much older than the window a quote may be and still count


class Block(StrEnum):
    """Why an entry whose rule came true was not made."""

    ALREADY_TRADED = "market already traded"
    SPREAD = "spread too wide"
    VOLUME = "24h volume too low or unknown"
    OPEN_POSITIONS = "too many open positions"
    DAILY_EXPOSURE = "daily exposure reached"
    NO_FILL = "no fill within the price limit"


class Engine:
    def __init__(self, store: StrategyStore, book_for: BookFor):
        self._store = store
        self._book_for = book_for
        self._mids: dict[str, deque[tuple[int, Decimal]]] = defaultdict(deque)
        self._bids: dict[str, Decimal] = {}
        self.blocked: Counter[tuple[int, str, Block]] = Counter()  # entries a limit stopped

    def observe(self, q: Quote) -> None:
        """Remember recent midpoints. Call once per quote, before stepping strategies."""
        if q.bid is None or q.mid is None:
            return
        self._bids[q.market.id] = q.bid
        seen = self._mids[q.market.id]
        if not seen or q.ts > seen[-1][0]:
            seen.append((q.ts, q.mid))
        while seen[0][0] < q.ts - KEEP_MIDS:
            seen.popleft()

    def step(self, sid: int, version: int, spec: StrategySpec, q: Quote, entries_on: bool) -> None:
        """Settle, then exit, then enter. At most one of them happens per quote."""
        pos = self._store.open_position(sid, q.market.id)
        if q.payout is not None:
            if pos:
                paid = Fill(pos.qty, pos.qty * q.payout, D(0))
                self._store.record_exit(pos, paid, q.ts, f"settled at {q.payout}", settled=True)
            return
        if not q.tradable:
            return
        if pos:
            self._try_exit(pos, q)
        elif entries_on and not self._daily_loss_hit(sid, spec, q.ts):
            self._try_entry(sid, version, spec, q)

    def _try_exit(self, pos: Position, q: Quote) -> None:
        """A position keeps the exits of the version it was opened under."""
        why = exit_reason(self._store.version(pos.strategy_id, pos.version).spec.exit, pos, q)
        if why and (book := self._book_for(q)) and (fill := sell(book, pos.qty, q.market.fee)):
            self._store.record_exit(pos, fill, q.ts, why)

    def _try_entry(self, sid: int, version: int, spec: StrategySpec, q: Quote) -> None:
        if not is_time_to_look(spec, q):
            return
        day, scan = trading_day(q.ts), spec.schedule is not None
        if scan and self._store.scanned(sid, day, q.market.id):
            return
        why = entry_reason(spec, q, self._move)
        if why and q.ask is not None:
            block = self._blocked_by(sid, spec, q) or self._buy(sid, version, spec, q, q.ask, why)
            if block and block is not Block.ALREADY_TRADED:
                self.blocked[sid, q.market.id, block] += 1
        if scan:  # last, so a failure above leaves the scan to be tried again
            self._store.claim_scan(sid, day, q.market.id)

    def _buy(
        self, sid: int, version: int, spec: StrategySpec, q: Quote, ask: Decimal, why: str
    ) -> Block | None:
        book, cap = self._book_for(q), highest_entry_price(spec, ask)
        if book and (fill := buy(book, dec(spec.position_usd), cap, q.market.fee, q.market.min_order)):
            self._store.record_entry(sid, version, q, fill, why)
            return None
        return Block.NO_FILL

    def _move(self, q: Quote, window: int) -> Decimal | None:
        """Needs a quote from about one window ago, so a gap in the data can't look like a move."""
        seen = self._mids[q.market.id]
        old = [m for t, m in seen if q.ts - window - WINDOW_SLACK <= t <= q.ts - window]
        return seen[-1][1] - old[-1] if old else None

    def _daily_loss_hit(self, sid: int, spec: StrategySpec, now: int) -> bool:
        """Realized today plus open positions marked at the bid. Pauses the strategy when it is too much."""
        cap = spec.risk.max_daily_loss_usd
        if not cap:
            return False
        result = self._store.realized_on(sid, trading_day(now))
        for p in self._store.positions(sid, open_only=True):
            if (bid := self._bids.get(p.market_id)) is not None:
                result += p.pnl + p.qty * bid
        if result > -dec(cap):
            return False
        self._store.set_status(sid, StrategyStatus.PAUSED, now, f"daily loss reached ${cap:g}")
        return True

    def _blocked_by(self, sid: int, spec: StrategySpec, q: Quote) -> Block | None:
        """The first limit that stops this entry, or None when it may go ahead."""
        r, day = spec.risk, trading_day(q.ts)
        held = self._store.positions(sid)
        here = [p for p in held if p.market_id == q.market.id]
        if len(here) >= r.max_entries_per_market:
            return Block.ALREADY_TRADED
        if spec.schedule and any(trading_day(p.opened_at) == day for p in here):
            return Block.ALREADY_TRADED
        if q.bid is None or q.ask is None or q.ask - q.bid > dec(r.max_spread):
            return Block.SPREAD
        if r.min_volume_24h and (q.volume_24h is None or q.volume_24h < dec(r.min_volume_24h)):
            return Block.VOLUME
        if sum(p.is_open for p in held) >= r.max_open_positions:
            return Block.OPEN_POSITIONS
        cap = r.max_daily_exposure_usd
        if cap and self._store.spent_on(sid, day) + dec(spec.position_usd) > dec(cap):
            return Block.DAILY_EXPOSURE
        return None
