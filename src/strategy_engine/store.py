"""SQLite state. An order and the position it changes are written in one transaction."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from .broker import Fill
from .spec import StrategySpec

D = Decimal
DAY_ZONE = ZoneInfo("America/New_York")

SCHEMA = """
CREATE TABLE IF NOT EXISTS strategies(
  id INTEGER PRIMARY KEY, status TEXT NOT NULL, live_version INTEGER, pinned_event TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS versions(
  strategy_id INTEGER, version INTEGER, spec TEXT NOT NULL, request TEXT, created INTEGER, approved INTEGER,
  PRIMARY KEY(strategy_id, version));
CREATE TABLE IF NOT EXISTS positions(
  id INTEGER PRIMARY KEY, strategy_id INTEGER, version INTEGER, ticker TEXT, event TEXT, qty INTEGER, bought INTEGER,
  cost TEXT, entry_price TEXT, proceeds TEXT DEFAULT '0', opened INTEGER, closed INTEGER, reason TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_open ON positions(strategy_id, ticker) WHERE closed IS NULL;
CREATE TABLE IF NOT EXISTS orders(
  id TEXT PRIMARY KEY, position_id INTEGER, side TEXT, qty INTEGER, notional TEXT, fee TEXT, ts INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS scans(strategy_id INTEGER, day TEXT, ticker TEXT, PRIMARY KEY(strategy_id, day, ticker));
CREATE TABLE IF NOT EXISTS events(ts INTEGER, strategy_id INTEGER, kind TEXT, detail TEXT);
"""


def day(ts: int) -> str:
    return datetime.fromtimestamp(ts, DAY_ZONE).date().isoformat()


class Store:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if path != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")

    # strategies and versions
    def create(self, spec: StrategySpec, request: str, now: int) -> int:
        with self.db:
            sid = self.db.execute("INSERT INTO strategies(status) VALUES('draft')").lastrowid
            self._add_version(sid, 1, spec, request, now)
        return sid

    def revise(self, sid: int, spec: StrategySpec, request: str, now: int) -> int:
        version = self.latest(sid)["version"] + 1
        with self.db:
            self._add_version(sid, version, spec, request, now)
        return version

    def _add_version(self, sid, version, spec, request, now):
        self.db.execute(
            "INSERT INTO versions VALUES(?,?,?,?,?,NULL)",
            (sid, version, spec.model_dump_json(), request, now),
        )

    def activate(self, sid: int, version: int, now: int, pinned_event: str | None) -> None:
        with self.db:
            self.db.execute(
                "UPDATE versions SET approved=? WHERE strategy_id=? AND version=?", (now, sid, version)
            )
            self.db.execute(
                "UPDATE strategies SET status='active', live_version=?, pinned_event=?, reason=NULL WHERE id=?",
                (version, pinned_event, sid),
            )
        self.log(now, sid, "activated", f"version {version}")

    def activated_at(self, sid: int) -> int:
        q = "SELECT approved FROM versions WHERE strategy_id=? AND version=?"
        return self.db.execute(q, (sid, self.strategy(sid)["live_version"])).fetchone()[0]

    def latest(self, sid: int) -> sqlite3.Row:
        return self.db.execute(
            "SELECT * FROM versions WHERE strategy_id=? ORDER BY version DESC LIMIT 1", (sid,)
        ).fetchone()

    def spec(self, sid: int, version: int) -> StrategySpec:
        row = self.db.execute(
            "SELECT spec FROM versions WHERE strategy_id=? AND version=?", (sid, version)
        ).fetchone()
        return StrategySpec.model_validate_json(row["spec"])

    def strategies(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM strategies ORDER BY id").fetchall()

    def strategy(self, sid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM strategies WHERE id=?", (sid,)).fetchone()

    def set_status(self, sid: int, status: str, now: int, reason: str) -> None:
        with self.db:
            self.db.execute("UPDATE strategies SET status=?, reason=? WHERE id=?", (status, reason, sid))
        self.log(now, sid, status, reason)

    # trading
    def open_position(self, sid: int, ticker: str) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT * FROM positions WHERE strategy_id=? AND ticker=? AND closed IS NULL", (sid, ticker)
        ).fetchone()

    def positions(self, sid: int, open_only: bool = False) -> list[sqlite3.Row]:
        extra = " AND closed IS NULL" if open_only else ""
        return self.db.execute(
            f"SELECT * FROM positions WHERE strategy_id=?{extra} ORDER BY id", (sid,)
        ).fetchall()

    def record_entry(
        self, sid: int, version: int, ticker: str, event: str, fill: Fill, now: int, why: str
    ) -> bool:
        n = self.db.execute(
            "SELECT COUNT(*) FROM positions WHERE strategy_id=? AND ticker=?", (sid, ticker)
        ).fetchone()[0]
        try:
            with self.db:
                pid = self.db.execute(
                    "INSERT INTO positions(strategy_id,version,ticker,event,qty,bought,cost,entry_price,opened)"
                    " VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        sid,
                        version,
                        ticker,
                        event,
                        fill.qty,
                        fill.qty,
                        str(fill.notional + fill.fee),
                        str(fill.avg),
                        now,
                    ),
                ).lastrowid
                self._order(f"{sid}:{ticker}:entry:{n + 1}", pid, "buy", fill, now, why)
        except sqlite3.IntegrityError:
            return False
        self.log(now, sid, "bought", f"{fill.qty} {ticker} at {fill.avg:.4f}, fee ${fill.fee}. {why}")
        return True

    def record_exit(self, pos: sqlite3.Row, fill: Fill, now: int, why: str) -> None:
        n = self.db.execute(
            "SELECT COUNT(*) FROM orders WHERE position_id=? AND side!='buy'", (pos["id"],)
        ).fetchone()[0]
        left = pos["qty"] - fill.qty
        side = "settle" if why.startswith("settled") else "sell"
        with self.db:
            self.db.execute(
                "UPDATE positions SET qty=?, proceeds=?, closed=?, reason=? WHERE id=?",
                (
                    left,
                    str(D(pos["proceeds"]) + fill.notional - fill.fee),
                    None if left else now,
                    why,
                    pos["id"],
                ),
            )
            self._order(f"{pos['id']}:exit:{n + 1}", pos["id"], side, fill, now, why)
        self.log(
            now,
            pos["strategy_id"],
            "sold",
            f"{fill.qty} {pos['ticker']} at {fill.avg:.4f}, fee ${fill.fee}. {why}",
        )

    def _order(self, oid, pid, side, fill, now, why):
        self.db.execute(
            "INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)",
            (oid, pid, side, fill.qty, str(fill.notional), str(fill.fee), now, why),
        )

    def claim_scan(self, sid: int, now: int, ticker: str) -> bool:
        """True the first time a strategy looks at this market today."""
        with self.db:
            cur = self.db.execute("INSERT OR IGNORE INTO scans VALUES(?,?,?)", (sid, day(now), ticker))
        return cur.rowcount == 1

    def scanned(self, sid: int, now: int, ticker: str) -> bool:
        q = "SELECT 1 FROM scans WHERE strategy_id=? AND day=? AND ticker=?"
        return self.db.execute(q, (sid, day(now), ticker)).fetchone() is not None

    def order_reason(self, position_id: int) -> str:
        q = "SELECT reason FROM orders WHERE position_id=? AND side='buy'"
        return self.db.execute(q, (position_id,)).fetchone()[0]

    def spent_today(self, sid: int, now: int) -> D:
        return sum((D(p["cost"]) for p in self.positions(sid) if day(p["opened"]) == day(now)), D(0))

    def realized_today(self, sid: int, now: int) -> D:
        return sum(
            (
                D(p["proceeds"]) - D(p["cost"])
                for p in self.positions(sid)
                if p["closed"] and day(p["closed"]) == day(now)
            ),
            D(0),
        )

    def log(self, now: int, sid: int, kind: str, detail: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO events VALUES(?,?,?,?)", (now, sid, kind, detail))

    def events(self, sid: int, limit: int = 20) -> list[sqlite3.Row]:
        rows = self.db.execute(
            "SELECT * FROM events WHERE strategy_id=? ORDER BY rowid DESC LIMIT ?", (sid, limit)
        ).fetchall()
        return rows[::-1]

    def pending_edit(self, sid: int) -> bool:
        s = self.strategy(sid)
        return self.latest(sid)["version"] != s["live_version"]

    def dump_spec(self, sid: int) -> str:
        return json.dumps(json.loads(self.latest(sid)["spec"]))
