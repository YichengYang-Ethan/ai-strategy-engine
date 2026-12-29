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
