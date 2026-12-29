"""Paper, demo and live never mix, and real money needs a person."""

import sys
from decimal import Decimal as D

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from support import T0

from strategy_engine.adapters import permit_file
from strategy_engine.adapters.kalshi_orders import DEMO, LIVE, KalshiOrders
from strategy_engine.domain.account import AccountKind, Permit
from strategy_engine.domain.market import Venue
from strategy_engine.interfaces import bootstrap, cli, render
from strategy_engine.interfaces.config import Config

LIVE_CONFIG = AccountKind.LIVE


def test_each_account_has_its_own_database_worker_and_port(tmp_path):
    all_ = [Config(tmp_path, k) for k in AccountKind]
    for part in ("database", "worker_pid", "worker_log", "port", "private_key"):
        assert len({getattr(c, part) for c in all_}) == 3
    assert all_[0].home == tmp_path  # paper stays where it always was


def test_the_account_is_paper_unless_asked(monkeypatch, tmp_path):
    monkeypatch.delenv("SE_ACCOUNT", raising=False)
    assert Config.from_env().account is AccountKind.PAPER
    assert bootstrap.account(Config(tmp_path)).exchange is None


def test_only_kalshi_takes_orders(tmp_path):
    assert set(bootstrap.venues(Config(tmp_path, AccountKind.DEMO))) == {Venue.KALSHI}
    assert set(bootstrap.venues(Config(tmp_path, AccountKind.LIVE))) == {Venue.KALSHI}


def test_an_account_without_a_key_says_what_to_do(tmp_path):
    a = bootstrap.account(Config(tmp_path, AccountKind.DEMO))
    assert a.exchange is None and "--account demo add-key" in a.problem


def test_the_demo_account_never_points_at_the_real_exchange(tmp_path, monkeypatch):
    hosts = []
    monkeypatch.setattr(bootstrap.KalshiOrders, "from_files", lambda host, *_: hosts.append(host))
    for kind in (AccountKind.DEMO, AccountKind.LIVE):
        bootstrap.account(Config(tmp_path, kind))
    assert hosts == [DEMO, LIVE]


def test_a_permit_survives_a_restart_and_a_damaged_one_counts_as_none(tmp_path):
    file = tmp_path / "live" / "permit.json"
    assert permit_file.read(file) is None
    permit_file.write(file, Permit(D(5), D(20), T0))
    assert permit_file.read(file) == Permit(D(5), D(20), T0)
    file.write_text('{"per_order": "5"}')
    assert permit_file.read(file) is None
    permit_file.remove(file)
    permit_file.remove(file)


def test_real_money_needs_a_terminal_and_the_exact_words(tmp_path, monkeypatch):
    config, permit = Config(tmp_path, LIVE_CONFIG), Permit(D(5), D(20), T0)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    with pytest.raises(SystemExit, match="person at a terminal"):
        cli.unlock_live(config, permit)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    with pytest.raises(SystemExit, match="Nothing changed"):
        cli.unlock_live(config, permit)
    with pytest.raises(SystemExit, match="Only the live account"):
        cli.unlock_live(Config(tmp_path, AccountKind.DEMO), permit)
    assert not config.permit.exists()


@pytest.mark.parametrize(
    ("market_id", "title"),
    [
        ("KXNBAGAME-27JAN01BOSUTA-UTA", "UTA vs BOS, Jan 1"),
        ("KXNFLGAME-27JAN03DENNE-NE", "NE vs DEN, Jan 3"),
        ("nba-lal-den-2026-12-23#LAL", "LAL vs DEN, Dec 23"),
        ("G-LAL", "G-LAL"),
    ],
)
def test_market_ids_read_as_games(market_id, title):
    assert render.market(market_id) == title


def test_a_key_is_stored_where_only_the_user_can_read_it(tmp_path, monkeypatch, capsys):
    source = tmp_path / "downloaded.txt"
    source.write_bytes(
        Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    monkeypatch.setattr("builtins.input", lambda _: " key-id ")
    monkeypatch.setattr(KalshiOrders, "cash", lambda _: D(100))
    monkeypatch.setattr(KalshiOrders, "holdings", lambda _: {})
    config = Config(tmp_path, AccountKind.DEMO)
    cli.add_key(config, source)
    assert config.private_key.stat().st_mode & 0o077 == 0
    assert config.key_id.read_text() == "key-id"
    assert "100" in capsys.readouterr().out

    source.write_bytes(b"not a real key")
    for wrong, why in ((source, "not a readable private key"), (tmp_path / "missing", "Can't open")):
        with pytest.raises(SystemExit, match=why):
            cli.add_key(config, wrong)
    assert b"PRIVATE KEY" in config.private_key.read_bytes()  # the working key is still there
    with pytest.raises(SystemExit, match="needs no key"):
        cli.add_key(Config(tmp_path), source)
