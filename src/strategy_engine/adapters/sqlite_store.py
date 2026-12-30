"""SQLite state. An order and the position it changes are written in one transaction."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path

from ..domain import journal
from ..domain.calendar import trading_day
from ..domain.fills import Fill
from ..domain.market import League, Quote, Venue
from ..domain.records import Event, Heartbeat, Mark, Position, Strategy, StrategyStatus, Ticket, Version
from ..domain.strategy import StrategySpec

D = Decimal

# Each entry moves the schema one version on. Never edit one that has shipped, add another.
MIGRATIONS = [
    """
    CREATE TABLE strategies(
      id INTEGER PRIMARY KEY, status TEXT NOT NULL, live_version INTEGER, pinned_event TEXT, reason TEXT);
    CREATE TABLE versions(
      strategy_id INTEGER NOT NULL REFERENCES strategies(id), number INTEGER NOT NULL, spec TEXT NOT NULL,
      request TEXT NOT NULL, created_at INTEGER NOT NULL, activated_at INTEGER,
      PRIMARY KEY(strategy_id, number));
    CREATE TABLE positions(
      id INTEGER PRIMARY KEY, strategy_id INTEGER NOT NULL REFERENCES strategies(id), version INTEGER NOT NULL,
      market_id TEXT NOT NULL, event_id TEXT NOT NULL, qty INTEGER NOT NULL, bought INTEGER NOT NULL,
      cost TEXT NOT NULL, entry_price TEXT NOT NULL, proceeds TEXT NOT NULL DEFAULT '0',
      opened_at INTEGER NOT NULL, closed_at INTEGER, entry_reason TEXT NOT NULL, exit_reason TEXT);
    CREATE UNIQUE INDEX one_open_position ON positions(strategy_id, market_id) WHERE closed_at IS NULL;
    CREATE TABLE orders(
      id TEXT PRIMARY KEY, position_id INTEGER NOT NULL REFERENCES positions(id), side TEXT NOT NULL,
      qty INTEGER NOT NULL, notional TEXT NOT NULL, fee TEXT NOT NULL, ts INTEGER NOT NULL, reason TEXT NOT NULL);
    CREATE TABLE scans(
      strategy_id INTEGER NOT NULL, day TEXT NOT NULL, market_id TEXT NOT NULL,
      PRIMARY KEY(strategy_id, day, market_id));
    CREATE TABLE events(
      ts INTEGER NOT NULL, strategy_id INTEGER NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
    CREATE INDEX events_by_strategy ON events(strategy_id);
    """,
    "CREATE TABLE marks(market_id TEXT PRIMARY KEY, ts INTEGER NOT NULL, bid TEXT)",
    """
    CREATE TABLE tickets(
      id TEXT PRIMARY KEY, strategy_id INTEGER NOT NULL, version INTEGER NOT NULL, market_id TEXT NOT NULL,
      side TEXT NOT NULL, qty INTEGER NOT NULL, limit_price TEXT NOT NULL, ts INTEGER NOT NULL, why TEXT NOT NULL,
      UNIQUE(strategy_id, market_id));
    CREATE TABLE heartbeat(id INTEGER PRIMARY KEY CHECK(id=1), ts INTEGER NOT NULL, markets INTEGER NOT NULL)
    """,
    """
    ALTER TABLE positions ADD COLUMN venue TEXT NOT NULL DEFAULT '';
    ALTER TABLE positions ADD COLUMN league TEXT NOT NULL DEFAULT '';
    ALTER TABLE tickets ADD COLUMN venue TEXT NOT NULL DEFAULT '';
    ALTER TABLE tickets ADD COLUMN league TEXT NOT NULL DEFAULT '';
    UPDATE positions SET venue=(SELECT json_extract(spec, '$.universe.venue') FROM versions v
      WHERE v.strategy_id=positions.strategy_id AND v.number=positions.version);
    UPDATE positions SET league=(SELECT json_extract(spec, '$.universe.league') FROM versions v
      WHERE v.strategy_id=positions.strategy_id AND v.number=positions.version);
    UPDATE tickets SET venue=(SELECT json_extract(spec, '$.universe.venue') FROM versions v
      WHERE v.strategy_id=tickets.strategy_id AND v.number=tickets.version);
    UPDATE tickets SET league=(SELECT json_extract(spec, '$.universe.league') FROM versions v
      WHERE v.strategy_id=tickets.strategy_id AND v.number=tickets.version);
    DROP TABLE heartbeat;
    CREATE TABLE heartbeat(venue TEXT PRIMARY KEY, ts INTEGER NOT NULL, markets INTEGER NOT NULL)
    """,
]


class SqliteStore:
    def __init__(self, path: Path | str = ":memory:"):
        # The web server may open, use and close one store on different threads, one after another. Never two at once.
        self._db = sqlite3.connect(str(path), timeout=10, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        # WAL lets the chat read while the worker writes. Switching to it fails at once if another connection is
        # open, whatever the timeout, so do it only when it is needed.
        if str(path) != ":memory:" and self._db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._migrate()

    def _migrate(self) -> None:
        """Take the write lock before reading the version, so two processes can't both upgrade."""
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            done = self._db.execute("PRAGMA user_version").fetchone()[0]
            if done > len(MIGRATIONS):
                raise RuntimeError("this database was made by a newer version of the engine")
            for script in MIGRATIONS[done:]:
                for statement in script.split(";"):
                    self._db.execute(statement)
            self._db.execute(f"PRAGMA user_version={len(MIGRATIONS)}")

    def snapshot(self) -> SqliteStore:
        copy = SqliteStore()
        self._db.backup(copy._db)
        return copy

    # strategies and versions
    def create(self, spec: StrategySpec, request: str, now: int) -> int:
        with self._db:
            cur = self._db.execute("INSERT INTO strategies(status) VALUES(?)", (StrategyStatus.DRAFT,))
            sid = int(cur.lastrowid or 0)
            self._add_version(sid, 1, spec, request, now)
        return sid

    def revise(self, sid: int, spec: StrategySpec, request: str, now: int) -> int:
        number = self.version(sid).number + 1
        with self._db:
            self._add_version(sid, number, spec, request, now)
        return number

    def _add_version(self, sid: int, number: int, spec: StrategySpec, request: str, now: int) -> None:
        row = (sid, number, spec.model_dump_json(), request, now)
        self._db.execute("INSERT INTO versions VALUES(?,?,?,?,?,NULL)", row)

    def activate(self, sid: int, version: int, now: int, pinned_event: str | None) -> None:
        with self._db:
            self._db.execute(
                "UPDATE versions SET activated_at=? WHERE strategy_id=? AND number=?", (now, sid, version)
            )
            self._db.execute(
                "UPDATE strategies SET status=?, live_version=?, pinned_event=?, reason=NULL WHERE id=?",
                (StrategyStatus.ACTIVE, version, pinned_event, sid),
            )
            self._log(sid, now, "activated", f"version {version}")

    def set_status(self, sid: int, status: StrategyStatus, now: int, reason: str) -> None:
        with self._db:
            self._db.execute("UPDATE strategies SET status=?, reason=? WHERE id=?", (status, reason, sid))
            self._log(sid, now, status, reason)

    def strategy(self, sid: int) -> Strategy:
        row = self._db.execute("SELECT * FROM strategies WHERE id=?", (sid,)).fetchone()
        if row is None:
            raise ValueError(f"there is no strategy {sid}")
        return _strategy(row)

    def strategies(self) -> Sequence[Strategy]:
        return [_strategy(r) for r in self._db.execute("SELECT * FROM strategies ORDER BY id")]

    def version(self, sid: int, number: int | None = None) -> Version:
        sql = "SELECT * FROM versions WHERE strategy_id=? AND (? IS NULL OR number=?) ORDER BY number DESC"
        r = self._db.execute(sql, (sid, number, number)).fetchone()
        spec = StrategySpec.model_validate_json(r["spec"])
        return Version(sid, r["number"], spec, r["request"], r["created_at"], r["activated_at"])

    # positions and orders
    def open_position(self, sid: int, market_id: str) -> Position | None:
        sql = "SELECT * FROM positions WHERE strategy_id=? AND market_id=? AND closed_at IS NULL"
        row = self._db.execute(sql, (sid, market_id)).fetchone()
        return _position(row) if row else None

    def positions(self, sid: int, open_only: bool = False) -> Sequence[Position]:
        sql = "SELECT * FROM positions WHERE strategy_id=? AND (closed_at IS NULL OR NOT ?) ORDER BY id"
        return [_position(r) for r in self._db.execute(sql, (sid, open_only))]

    def record_entry(
        self, sid: int, version: int, quote: Quote, fill: Fill, why: str, ticket: str | None = None
    ) -> bool:
        """False if this strategy already holds the market. The unique index decides, not a prior check."""
        m, now = quote.market, quote.ts
        sql = "SELECT COUNT(*) FROM positions WHERE strategy_id=? AND market_id=?"
        nth = self._db.execute(sql, (sid, m.id)).fetchone()[0] + 1
        held = (fill.qty, fill.qty, str(fill.notional + fill.fee))
        try:
            with self._db:
                cur = self._db.execute(
                    "INSERT INTO positions(strategy_id, version, venue, league, market_id, event_id, qty,"
                    " bought, cost, entry_price, opened_at, entry_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (sid, version, m.venue, m.league, m.id, m.event_id, *held, str(fill.avg), now, why),
                )
                self._order(f"{sid}:{m.id}:entry:{nth}", int(cur.lastrowid or 0), "buy", fill, now, why)
                text = journal.trade(fill, m.id, why)
                self._log(sid, now, "bought", text)
                self._db.execute("DELETE FROM tickets WHERE id=?", (ticket,))
        except sqlite3.IntegrityError:
            return False
        return True

    def record_exit(
        self, pos: Position, fill: Fill, now: int, why: str, settled: bool = False, ticket: str | None = None
    ) -> None:
        sql = "SELECT COUNT(*) FROM orders WHERE position_id=? AND side!='buy'"
        nth = self._db.execute(sql, (pos.id,)).fetchone()[0] + 1
        left = pos.qty - fill.qty
        proceeds = pos.proceeds + fill.notional - fill.fee
        with self._db:
            self._db.execute(
                "UPDATE positions SET qty=?, proceeds=?, closed_at=?, exit_reason=? WHERE id=?",
                (left, str(proceeds), None if left else now, why, pos.id),
            )
            self._order(f"{pos.id}:exit:{nth}", pos.id, "settle" if settled else "sell", fill, now, why)
            text = journal.trade(fill, pos.market_id, why)
            self._log(pos.strategy_id, now, "settled" if settled else "sold", text)
            self._db.execute("DELETE FROM tickets WHERE id=?", (ticket,))

    # orders on their way to an exchange
    def add_ticket(self, t: Ticket) -> bool:
        row = (t.id, t.strategy_id, t.version, t.market_id, t.side, t.qty, str(t.limit), t.ts, t.why)
        held = "SELECT 1 FROM positions WHERE strategy_id=? AND market_id=? AND closed_at IS NULL"
        sql = (
            "INSERT OR IGNORE INTO tickets(id, strategy_id, version, market_id, side, qty, limit_price, ts, why,"
            f" venue, league) SELECT ?,?,?,?,?,?,?,?,?,?,? WHERE ?='sell' OR NOT EXISTS({held})"
        )
        with self._db:
            cur = self._db.execute(sql, (*row, t.venue, t.league, t.side, t.strategy_id, t.market_id))
        return cur.rowcount == 1

    def open_ticket(self, sid: int, market_id: str) -> Ticket | None:
        return next(
            (t for t in self.open_tickets() if (t.strategy_id, t.market_id) == (sid, market_id)), None
        )

    def open_tickets(self) -> Sequence[Ticket]:
        rows = self._db.execute("SELECT * FROM tickets ORDER BY ts").fetchall()
        return [_ticket(r) for r in rows]

    def drop_ticket(self, tid: str) -> None:
        with self._db:
            self._db.execute("DELETE FROM tickets WHERE id=?", (tid,))

    def beat(self, venue: Venue, beat: Heartbeat) -> None:
        with self._db:
            row = (venue, beat.ts, beat.markets)
            self._db.execute("INSERT OR REPLACE INTO heartbeat VALUES(?,?,?)", row)

    def heartbeats(self) -> Mapping[Venue, Heartbeat]:
        rows = self._db.execute("SELECT * FROM heartbeat")
        return {Venue(r["venue"]): Heartbeat(r["ts"], r["markets"]) for r in rows}

    def _order(self, oid: str, pid: int, side: str, fill: Fill, now: int, why: str) -> None:
        row = (oid, pid, side, fill.qty, str(fill.notional), str(fill.fee), now, why)
        self._db.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)", row)

    # daily totals and scans
    def spent_on(self, sid: int, day: str) -> Decimal:
        return sum((p.cost for p in self.positions(sid) if trading_day(p.opened_at) == day), D(0))

    def realized_on(self, sid: int, day: str) -> Decimal:
        closed = (p for p in self.positions(sid) if p.closed_at and trading_day(p.closed_at) == day)
        return sum((p.pnl for p in closed), D(0))

    def claim_scan(self, sid: int, day: str, market_id: str) -> bool:
        with self._db:
            cur = self._db.execute("INSERT OR IGNORE INTO scans VALUES(?,?,?)", (sid, day, market_id))
        return cur.rowcount == 1

    def scanned(self, sid: int, day: str, market_id: str) -> bool:
        sql = "SELECT 1 FROM scans WHERE strategy_id=? AND day=? AND market_id=?"
        return self._db.execute(sql, (sid, day, market_id)).fetchone() is not None

    # latest quotes of held markets
    def save_marks(self, marks: Sequence[Mark]) -> None:
        rows = [(m.market_id, m.ts, None if m.bid is None else str(m.bid)) for m in marks]
        with self._db:
            self._db.executemany("INSERT OR REPLACE INTO marks VALUES(?,?,?)", rows)

    def marks(self) -> Mapping[str, Mark]:
        rows = self._db.execute("SELECT * FROM marks")
        return {
            r["market_id"]: Mark(r["market_id"], r["ts"], D(r["bid"]) if r["bid"] else None) for r in rows
        }

    def close(self) -> None:
        self._db.close()

    # event log
    def log(self, sid: int, now: int, kind: str, detail: str) -> None:
        with self._db:
            self._log(sid, now, kind, detail)

    def _log(self, sid: int, now: int, kind: str, detail: str) -> None:
        self._db.execute("INSERT INTO events VALUES(?,?,?,?)", (now, sid, kind, detail))

    def events(self, sid: int, limit: int = 20) -> Sequence[Event]:
        sql = "SELECT * FROM events WHERE strategy_id=? ORDER BY rowid DESC LIMIT ?"
        rows = self._db.execute(sql, (sid, limit)).fetchall()
        return [Event(r["ts"], r["kind"], r["detail"]) for r in reversed(rows)]


def _strategy(r: sqlite3.Row) -> Strategy:
    return Strategy(r["id"], StrategyStatus(r["status"]), r["live_version"], r["pinned_event"], r["reason"])


def _ticket(r: sqlite3.Row) -> Ticket:
    return Ticket(
        id=r["id"],
        strategy_id=r["strategy_id"],
        version=r["version"],
        venue=Venue(r["venue"]),
        league=League(r["league"]),
        market_id=r["market_id"],
        side=r["side"],
        qty=r["qty"],
        limit=D(r["limit_price"]),
        ts=r["ts"],
        why=r["why"],
    )


def _position(r: sqlite3.Row) -> Position:
    return Position(
        id=r["id"],
        strategy_id=r["strategy_id"],
        version=r["version"],
        venue=Venue(r["venue"]),
        league=League(r["league"]),
        market_id=r["market_id"],
        event_id=r["event_id"],
        qty=r["qty"],
        bought=r["bought"],
        cost=D(r["cost"]),
        entry_price=D(r["entry_price"]),
        proceeds=D(r["proceeds"]),
        opened_at=r["opened_at"],
        closed_at=r["closed_at"],
        entry_reason=r["entry_reason"],
        exit_reason=r["exit_reason"],
    )
