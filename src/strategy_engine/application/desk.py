"""Where an order goes once the engine has decided on it: the local books, or a real exchange.

The engine is the same either way. It works out a fill from the visible order book. On paper that fill is the
result. On an exchange it is the plan: the quantity, and the worst price it may pay.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Literal, Protocol

from ..domain.account import AccountKind, Permit
from ..domain.calendar import trading_day
from ..domain.fills import Fill
from ..domain.market import Quote
from ..domain.records import Position, Ticket
from ..ports import (
    Clock,
    Exchange,
    OrderNotSeen,
    OrderRejected,
    OutcomeUnknown,
    SourceUnavailable,
    StrategyStore,
)
from .exposure import Exposure

log = logging.getLogger(__name__)
READ_LAG = 10  # seconds before an order's state on the exchange is believed
RETRY = 60  # seconds before buying again in a market where the exchange refused an order
GIVE_UP = 120  # seconds after which an order the exchange never lists is taken as not received


class Block(StrEnum):
    """Why an entry whose rule came true was not made."""

    ALREADY_TRADED = "market already traded"
    SPREAD = "spread too wide"
    VOLUME = "24h volume too low or unknown"
    OTHER_TEAM = "already holds the other team"
    PAST_EXIT = "the price is already past an exit, so it would sell at once"
    NO_ROOM = "the take profit would be at $1 or more, which no price reaches"
    OPEN_POSITIONS = "too many open positions"
    DAILY_EXPOSURE = "daily exposure reached"
    NO_FILL = "no fill within the price limit"
    REFUSED = "the exchange refused the order"
    LOSS_UNKNOWN = "a held market has no price, so today's loss is not known"
    LOCKED = "the account is locked"
    ACCOUNT_LIMIT = "over the account's spending limit"


@dataclass(frozen=True, slots=True)
class Account:
    kind: AccountKind = AccountKind.PAPER
    exchange: Exchange | None = None  # None on paper, and when no key is set up
    permit: Callable[[], Permit | None] = lambda: None  # read before every order, so a lock works at once
    problem: str = ""  # why there is no exchange, in words for the user


PAPER = Account()


class Desk(Protocol):
    def waiting(self, sid: int, q: Quote) -> bool:
        """True while the outcome of an earlier order in this market is still being worked out."""
        ...

    def buy(
        self, sid: int, version: int, q: Quote, plan: Fill, budget: Decimal, why: str
    ) -> Block | None: ...
    def sell(self, pos: Position, q: Quote, plan: Fill, why: str) -> None: ...


class PaperDesk:
    def __init__(self, store: StrategyStore):
        self._store = store

    def waiting(self, sid: int, q: Quote) -> bool:
        return False

    def buy(self, sid: int, version: int, q: Quote, plan: Fill, budget: Decimal, why: str) -> Block | None:
        self._store.record_entry(sid, version, q, plan, why)
        return None

    def sell(self, pos: Position, q: Quote, plan: Fill, why: str) -> None:
        self._store.record_exit(pos, plan, q.ts, why)


class ExchangeDesk:
    """Saves a ticket, sends it once, and records what the exchange says. An unclear answer is looked up later."""

    def __init__(self, store: StrategyStore, account: Account, clock: Clock):
        self._store, self._account, self._clock = store, account, clock
        self._exposure = Exposure(store)
        self._told: set[tuple[int, str, str]] = set()
        self._refused: dict[tuple[int, str], int] = {}  # when, by strategy and market

    def waiting(self, sid: int, q: Quote) -> bool:
        t = self._store.open_ticket(sid, q.market.id)
        if t is None:
            return False
        age = self._clock() - t.ts
        if self._account.exchange is None or age < READ_LAG:
            return True
        try:
            self._finish(t, q, self._account.exchange.find(t))
        except OrderNotSeen:
            if age > GIVE_UP:
                self._drop(t, "order never reached the exchange")
        except SourceUnavailable as e:
            log.warning("can't look up order %s yet: %s", t.id, e)
        return True

    def buy(self, sid: int, version: int, q: Quote, plan: Fill, budget: Decimal, why: str) -> Block | None:
        permit = self._account.permit()
        if self._account.exchange is None or permit is None:
            return Block.LOCKED
        if permit.until is not None and self._clock() >= permit.until:
            return Block.LOCKED
        if self._clock() < self._refused.get((sid, q.market.id), -RETRY) + RETRY:
            return Block.REFUSED
        # The book can move before the order lands, so count every contract at the worst price allowed.
        limit = plan.worst or plan.avg
        qty = min(plan.qty, int((min(budget, permit.per_order) - plan.fee) / limit))
        spent = self._exposure.spent_by_all(trading_day(self._clock()))
        if qty < q.market.min_order or spent + qty * limit + plan.fee > permit.per_day:
            return Block.ACCOUNT_LIMIT
        plan = Fill(qty, qty * limit, plan.fee, limit)
        return self._send("buy", sid, version, q, plan, why)

    def sell(self, pos: Position, q: Quote, plan: Fill, why: str) -> None:
        """Allowed on a locked account too: it only ever reduces what is held."""
        if self._account.exchange is not None:
            self._send("sell", pos.strategy_id, pos.version, q, plan, why)

    def _send(
        self, side: Literal["buy", "sell"], sid: int, version: int, q: Quote, plan: Fill, why: str
    ) -> Block | None:
        """A reason when the exchange clearly did nothing."""
        assert self._account.exchange is not None
        limit = plan.worst or plan.avg
        m, now = q.market, self._clock()
        t = Ticket(uuid.uuid4().hex, sid, version, m.venue, m.league, m.id, side, plan.qty, limit, now, why)
        if not self._store.add_ticket(t):
            return Block.ALREADY_TRADED  # another process got here first
        try:
            return None if self._finish(t, q, self._account.exchange.send(t)) else Block.NO_FILL
        except OrderRejected as e:
            self._drop(t, str(e))
            self._refused[sid, q.market.id] = t.ts
            return Block.REFUSED
        except OutcomeUnknown as e:
            self._note(t, f"no clear answer, looking it up: {e}")
            return None

    def _finish(self, t: Ticket, q: Quote, fill: Fill | None) -> bool:
        if fill is None:
            self._drop(t, "nothing filled")
        elif t.side == "buy":
            self._store.record_entry(t.strategy_id, t.version, q, fill, t.why, ticket=t.id)
        elif pos := self._store.open_position(t.strategy_id, t.market_id):
            self._store.record_exit(pos, fill, self._clock(), t.why, ticket=t.id)
        return fill is not None

    def _drop(self, t: Ticket, reason: str) -> None:
        self._store.drop_ticket(t.id)
        self._note(t, reason)

    def _note(self, t: Ticket, text: str) -> None:
        """Once per market and reason, because an exit is tried again every few seconds."""
        key = (t.strategy_id, t.market_id, f"{t.side}: {text}")
        if key not in self._told:
            self._told.add(key)
            detail = f"{t.side} {t.qty} {t.market_id} at {t.limit}: {text}"
            self._store.log(t.strategy_id, self._clock(), "order", detail)


def desk_for(account: Account, store: StrategyStore, clock: Clock) -> Desk:
    return PaperDesk(store) if account.kind is AccountKind.PAPER else ExchangeDesk(store, account, clock)
