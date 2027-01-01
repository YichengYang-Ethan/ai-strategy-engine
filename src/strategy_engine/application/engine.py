"""Applies the rules to one quote at a time. The same step() runs in the backtest and in the live worker."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Callable
from decimal import Decimal

from ..domain.calendar import trading_day
from ..domain.fills import Fill, buy, sell
from ..domain.market import Book, Quote
from ..domain.records import Position, StrategyStatus
from ..domain.rules import dec, entry_reason, exit_signal, highest_entry_price, is_time_to_look, past_exit
from ..domain.strategy import StrategySpec
from ..ports import StrategyStore
from .desk import Block, Desk, PaperDesk
from .exposure import Exposure

D = Decimal
BookFor = Callable[[Quote], Book | None]
KEEP_MIDS = 4 * 3600 + 120  # the longest price_change window, plus slack
WINDOW_SLACK = 90  # how much older than the window a quote may be and still count
ORDER_FAILED = {Block.NO_FILL, Block.REFUSED}  # the rule held but the order didn't, so a scan may try again


class Engine:
    def __init__(self, store: StrategyStore, book_for: BookFor, desk: Desk | None = None):
        self._store, self._exposure = store, Exposure(store)
        self._desk = desk or PaperDesk(store)
        self._book_for = book_for
        self._mids: dict[str, deque[tuple[int, Decimal, Decimal]]] = defaultdict(deque)
        self._bids: dict[str, Decimal] = {}
        self.blocked: Counter[tuple[int, str, Block]] = Counter()  # entries a limit stopped

    def observe(self, q: Quote) -> None:
        """Remember recent midpoints. Call once per quote, before stepping strategies."""
        if q.bid is None or q.ask is None or q.mid is None:
            return
        self._bids[q.market.id] = q.bid
        seen = self._mids[q.market.id]
        if not seen or q.ts > seen[-1][0]:
            seen.append((q.ts, q.mid, q.ask - q.bid))
        while seen[0][0] < q.ts - KEEP_MIDS:
            seen.popleft()

    def step(self, sid: int, version: int, spec: StrategySpec, q: Quote, entries_on: bool) -> None:
        """Settle, then exit, then enter. At most one of them happens per quote."""
        if self._desk.waiting(sid, q):
            return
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
        out = exit_signal(self._store.version(pos.strategy_id, pos.version).spec.exit, pos, q)
        if out and (book := self._book_for(q)) and (fill := sell(book, pos.qty, q.market.fee, out.floor)):
            self._desk.sell(pos, q, fill, out.why)

    def _try_entry(self, sid: int, version: int, spec: StrategySpec, q: Quote) -> None:
        if not is_time_to_look(spec, q):
            return
        day, scan = trading_day(q.ts), spec.schedule is not None
        if scan and self._store.scanned(sid, day, q.market.id):
            return
        spread = dec(spec.risk.max_spread)
        block, why = None, entry_reason(spec, q, lambda q, window: self._move(q, window, spread))
        if why and q.ask is not None:
            block = self._blocked_by(sid, spec, q) or self._buy(sid, version, spec, q, q.ask, why)
            if block and block is not Block.ALREADY_TRADED:
                self.blocked[sid, q.market.id, block] += 1
        if scan and block not in ORDER_FAILED:  # last, so an error above leaves the scan open as well
            self._store.claim_scan(sid, day, q.market.id)

    def _buy(
        self, sid: int, version: int, spec: StrategySpec, q: Quote, ask: Decimal, why: str
    ) -> Block | None:
        book, cap = self._book_for(q), highest_entry_price(spec, ask)
        if book and (fill := buy(book, dec(spec.position_usd), cap, q.market.fee, q.market.min_order)):
            return self._desk.buy(sid, version, q, fill, dec(spec.position_usd), why)
        return Block.NO_FILL

    def _move(self, q: Quote, window: int, max_spread: Decimal) -> Decimal | None:
        """Needs a quote from about one window ago, so a gap in the data can't look like a move.

        That quote needs a spread the strategy would trade at. Otherwise a new market whose bids are still arriving
        looks like a rising price.
        """
        seen = self._mids[q.market.id]
        for t, mid, spread in reversed(seen):
            if t < q.ts - window - WINDOW_SLACK:
                break
            if t <= q.ts - window and spread <= max_spread:
                return seen[-1][1] - mid
        return None

    def _daily_loss_hit(self, sid: int, spec: StrategySpec, now: int) -> bool:
        """Pauses the strategy when today's loss is too much."""
        cap = spec.risk.max_daily_loss_usd
        if not cap or self._result(sid, now)[0] > -dec(cap):
            return False
        self._store.set_status(sid, StrategyStatus.PAUSED, now, f"daily loss reached ${cap:g}")
        return True

    def _result(self, sid: int, now: int) -> tuple[Decimal, Decimal]:
        """Realized today plus open positions at the bid: with the bids we know, and if the others are worth 0."""
        known = worst = self._store.realized_on(sid, trading_day(now))
        marks = self._store.marks()  # what the last worker saw, for the first moments after a restart
        for p in self._store.positions(sid, open_only=True):
            bid = self._bids.get(p.market_id)
            if bid is None and p.market_id in marks:
                bid = marks[p.market_id].bid
            if bid is not None:
                known += p.pnl + p.qty * bid
            worst += p.pnl + p.qty * (bid or D(0))
        return known, worst

    def _blocked_by(self, sid: int, spec: StrategySpec, q: Quote) -> Block | None:
        """The first limit that stops this entry, or None when it may go ahead."""
        r, day = spec.risk, trading_day(q.ts)
        held = self._store.positions(sid)
        here = [p for p in held if p.market_id == q.market.id]
        if len(here) >= r.max_entries_per_market:
            return Block.ALREADY_TRADED
        if spec.schedule and any(trading_day(p.opened_at) == day for p in here):
            return Block.ALREADY_TRADED
        if r.one_team_per_game and self._exposure.holds_opponent(sid, q.market):
            return Block.OTHER_TEAM
        if q.bid is None or q.ask is None or q.ask - q.bid > dec(r.max_spread):
            return Block.SPREAD
        if past_exit(spec.exit, q.bid, q.ask):
            return Block.PAST_EXIT
        if spec.exit.take_profit_points and q.ask + dec(spec.exit.take_profit_points) >= 1:
            return Block.NO_ROOM
        if r.min_volume_24h and (q.volume_24h is None or q.volume_24h < dec(r.min_volume_24h)):
            return Block.VOLUME
        if self._exposure.open_count(sid) >= r.max_open_positions:
            return Block.OPEN_POSITIONS
        cap = r.max_daily_exposure_usd
        if cap and self._exposure.spent_on(sid, day) + dec(spec.position_usd) > dec(cap):
            return Block.DAILY_EXPOSURE
        if r.max_daily_loss_usd and self._result(sid, q.ts)[1] <= -dec(r.max_daily_loss_usd):
            return Block.LOSS_UNKNOWN
        return None
