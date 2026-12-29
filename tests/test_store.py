import sqlite3

import pytest
from support import T0, make

from strategy_engine.adapters.sqlite_store import MIGRATIONS, SqliteStore


def test_schema_version_is_kept_and_data_survives_reopening(tmp_path):
    path = tmp_path / "s.db"
    sid = SqliteStore(path).create(make(), "test", T0)
    assert SqliteStore(path).version(sid).spec == make()
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)


def test_a_newer_database_is_refused(tmp_path):
    path = tmp_path / "s.db"
    sqlite3.connect(path).execute(f"PRAGMA user_version={len(MIGRATIONS) + 1}")
    with pytest.raises(RuntimeError, match="newer version"):
        SqliteStore(path)


def test_an_older_database_learns_where_its_positions_are(tmp_path):
    path = tmp_path / "s.db"
    old = sqlite3.connect(path)
    for script in MIGRATIONS[:3]:
        old.executescript(script)
    old.execute("INSERT INTO strategies(id, status, live_version) VALUES(1, 'active', 1)")
    spec = make(universe=dict(venue="polymarket")).model_dump_json()
    old.execute("INSERT INTO versions VALUES(1, 1, ?, 'x', 0, 0)", (spec,))
    old.execute(
        "INSERT INTO positions(strategy_id, version, market_id, event_id, qty, bought, cost, entry_price,"
        " opened_at, entry_reason) VALUES(1, 1, 'm', 'e', 5, 5, '1', '0.2', 0, 'x')"
    )
    old.execute("INSERT INTO tickets VALUES('t', 1, 1, 'n', 'buy', 5, '0.2', 0, 'x')")
    old.execute("PRAGMA user_version=3")
    old.commit()
    store = SqliteStore(path)
    [p], [t] = store.positions(1), store.open_tickets()
    assert (p.venue, p.league, t.venue, t.league) == ("polymarket", "NBA", "polymarket", "NBA")
