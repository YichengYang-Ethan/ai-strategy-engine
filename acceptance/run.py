"""Runs the brief against the real thing: real model, real market data, the real server and worker.

make acceptance      writes docs/acceptance.md and fails if any check fails
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
from bisect import bisect_right
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from strategy_engine.adapters.codex import CodexCli
from strategy_engine.adapters.espn import Espn
from strategy_engine.adapters.http import JsonClient
from strategy_engine.adapters.kalshi import BASE, PER_SECOND, Kalshi
from strategy_engine.adapters.kalshi_orders import DEMO, KalshiOrders
from strategy_engine.adapters.pace import SharedPace
from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.backtest import Replay, load
from strategy_engine.application.service import NotAllowed, Service
from strategy_engine.application.worker import Worker
from strategy_engine.domain.account import AccountKind
from strategy_engine.domain.calendar import trading_day
from strategy_engine.domain.market import Bar, Book, League, Market, Quote, Venue
from strategy_engine.domain.records import Position
from strategy_engine.domain.strategy import StrategySpec
from strategy_engine.interfaces import daemon
from strategy_engine.interfaces.bootstrap import build_service, venues
from strategy_engine.interfaces.config import Config
from strategy_engine.ports import SourceUnavailable

PORT = 8399
ROOT = Path(__file__).parents[1]
HTTP = JsonClient(BASE, PER_SECOND, pace=SharedPace(httpx.URL(BASE).host))  # shares its pace with the worker
KALSHI = Kalshi(HTTP)
SCORES = Espn()
PROMPTS = {
    "price": "Buy $100 of the Lakers winning if their probability drops below 35%. "
    "Take profit at 60% and cut losses at 20%.",
    "momentum": "Find NBA markets where the implied probability has increased by more than 10 percentage points "
    "in the last five minutes. Enter with $50 and exit after a further five-point increase.",
    "event": "If an NBA favorite is losing at halftime but was priced above 70% before the game, "
    "buy $25 worth of their win contract.",
    "recurring": "Every morning, scan upcoming NFL games for underdogs priced between 20¢ and 30¢. "
    "Allocate $20 per position with a maximum daily exposure of $100.",
    "edit": "Modify my existing strategy to exclude games with low liquidity, reduce position sizes by half "
    "and pause trading if my daily losses exceed $50.",
}


@dataclass
class Report:
    rows: list[tuple[str, str, bool, str]] = field(default_factory=list)

    def check(self, part: str, what: str, ok: object, evidence: object = "") -> None:
        self.rows.append((part, what, bool(ok), str(evidence).replace("\n", " ").replace("|", "/")[:400]))
        print("PASS" if ok else "FAIL", part, "-", what, "-", self.rows[-1][3], flush=True)


class Chat:
    """One conversation over HTTP, the way the page does it."""

    def __init__(self, http: httpx.Client, store: Path):
        self.http, self.store = http, store
        self.turns: list[dict[str, str]] = []
        self.sid: int | None = None

    def say(self, text: str) -> dict[str, Any]:
        self.turns.append({"who": "user", "text": text})
        r = self.http.post("/api/chat", json={"turns": self.turns, "strategy_id": self.sid})
        r.raise_for_status()
        reply: dict[str, Any] = r.json()
        self.sid = reply["strategy_id"]
        said = "\n".join([reply["message"], *reply["questions"], *reply["assumptions"]])
        self.turns.append({"who": "agent", "text": said[:4000]})
        return reply

    def do(self, action: str) -> Any:
        r = self.http.post(f"/api/strategies/{self.sid}/{action}")
        r.raise_for_status()
        return r.json()

    def detail(self) -> dict[str, Any]:
        found: dict[str, Any] = self.http.get(f"/api/strategies/{self.sid}").json()
        return found

    def spec(self) -> StrategySpec:
        return SqliteStore(self.store).version(self.sid or 0).spec

    def activate(self) -> dict[str, Any]:
        found: dict[str, Any] = self.do(f"activate?version={self.detail()['draft']['version']}")
        return found


def until(check: Callable[[], Any], seconds: float = 40) -> Any:
    end = time.time() + seconds
    while time.time() < end:
        if found := check():
            return found
        time.sleep(1)
    return check()


def halftime_spec() -> StrategySpec:
    return StrategySpec.model_validate(
        {
            "name": "Losing favorite",
            "universe": {"venue": "kalshi", "league": "NBA", "team": None, "scope": "every_game"},
            "entry_match": "all",
            "entry": [
                {"type": "pregame_price", "op": "above", "value": 0.70},
                {"type": "halftime_score", "team_is": "losing"},
            ],
            "position_usd": 25,
            "exit": {},
            "risk": {
                "max_open_positions": 5,
                "max_entries_per_market": 1,
                "max_spread": 0.05,
                "max_slippage": 0.02,
                "one_team_per_game": True,
            },
        }
    )


def levels(s: StrategySpec) -> list[tuple[str, str, float]]:
    return [(c.type, str(c.op), c.value) for c in s.entry if c.type in ("price_level", "pregame_price")]


def tested(r: Report, name: str, c: Chat) -> None:
    p = c.do("preview")
    r.check(
        name, "Finds the markets", p["markets"], f"{len(p['markets'])} contracts, such as {p['markets'][:2]}"
    )
    r.check(name, "Names its data sources", p["sources"], "; ".join(p["sources"]))
    last = c.do("backtest")[-1]
    r.check(name, "Tested on finished games", last["games"] > 0,
            f"{last['games']} games, {len(last['trades'])} trades, {last['winners']} winners, ${last['pnl']:+.2f}")  # fmt: skip


def price_and_edit(r: Report, c: Chat) -> None:
    first = c.say(PROMPTS["price"])
    r.check("1 Price", "Asks what is unclear", first["action"] == "clarify", first["questions"])
    if first["action"] == "clarify":
        c.say("Every Lakers game.")
    s = c.spec()
    ok = (s.universe.team, s.universe.scope, s.position_usd) == ("LAL", "every_game", 100)
    ok = ok and levels(s) == [("price_level", "below", 0.35)]
    ok = ok and (s.exit.take_profit_price, s.exit.stop_loss_price) == (0.60, 0.20)
    r.check("1 Price", "Strategy says what the user said", ok, f"{levels(s)}, ${s.position_usd:g}, exits {s.exit.take_profit_price}/{s.exit.stop_loss_price}")  # fmt: skip
    tested(r, "1 Price", c)
    before = c.detail()["draft"]["version"]
    c.say("Yes")
    after = c.detail()["draft"]["version"]
    r.check("1 Price", "Saying yes to a draft does not make another version", before == after, f"version {before}, then {after}")  # fmt: skip
    r.check(
        "1 Price",
        "Nothing runs before approval",
        c.detail()["summary"]["status"] == "draft",
        "status is draft",
    )
    r.check(
        "1 Price", "Runs after approval", c.activate()["summary"]["status"] == "active", "status is active"
    )

    c.say(PROMPTS["edit"])
    s, d = c.spec(), c.detail()
    ok = s.position_usd == 50 and s.risk.max_daily_loss_usd == 50 and bool(s.risk.min_volume_24h)
    ok = ok and levels(s) == [("price_level", "below", 0.35)] and s.exit.take_profit_price == 0.60
    r.check("5 Refinement", "Changes the three things and nothing else", ok, f"${s.position_usd:g} per position, 24h volume over {s.risk.min_volume_24h:g}, pause at ${s.risk.max_daily_loss_usd:g}")  # fmt: skip
    waits = d["live"]["version"] == 1 and d["draft"]["version"] == 2
    r.check(
        "5 Refinement",
        "Old version runs until the edit is approved",
        waits,
        "version 1 live, version 2 draft",
    )
    d = c.activate()
    r.check(
        "5 Refinement",
        "Edit replaces it after approval",
        d["live"]["version"] == 2 and not d["draft"],
        "version 2 live",
    )


def momentum(r: Report, c: Chat) -> None:
    c.say(PROMPTS["momentum"])
    s = c.spec()
    e = s.entry[0]
    ok = e.type == "price_change" and (e.op, e.points, e.window_minutes) == ("up_more_than", 0.10, 5)
    ok = ok and (s.position_usd, s.exit.take_profit_points, s.universe.team) == (50, 0.05, None)
    r.check("2 Momentum", "Strategy says what the user said", ok, f"{e.model_dump()}, ${s.position_usd:g}, exit at +{s.exit.take_profit_points}")  # fmt: skip
    tested(r, "2 Momentum", c)
    data = load(KALSHI, SCORES, s, 10)
    trades = replay(s, data)[0].positions(1)
    good = [t for t in trades if t.exit_reason and "take profit" in t.exit_reason]
    r.check("2 Momentum", "Worker trades it on replayed real games", good, f"{len(trades)} trades. First: {trades[0].entry_reason}, then {trades[0].exit_reason}" if trades else "none")  # fmt: skip

    cap = max(1, -worst_moment(trades) // 2)  # half the worst loss without a limit, so that it binds
    capped = s.model_copy(update={"risk": s.risk.model_copy(update={"max_daily_loss_usd": cap})})
    store, sid = replay(capped, data)
    paused = [e for e in store.events(sid, 500) if e.kind == "paused"]
    late = [p for p in store.positions(sid) if paused and p.opened_at > paused[0].ts]
    r.check("Risk limits", "Pauses at the daily loss limit and opens nothing after (set so that it binds)", paused and not late, f"{paused[0].detail}. {len(store.positions(sid))} trades instead of {len(trades)}" if paused else "never paused")  # fmt: skip


def event(r: Report, c: Chat) -> None:
    if c.say(PROMPTS["event"])["action"] == "clarify":
        c.say("Every game, any favorite.")
    s = c.spec()
    half = [x for x in s.entry if x.type == "halftime_score"]
    ok = levels(s) == [("pregame_price", "above", 0.70)] and half and half[0].team_is == "losing"
    r.check("3 Event", "Strategy says what the user said", ok and s.position_usd == 25, f"{levels(s)}, losing at halftime, ${s.position_usd:g}")  # fmt: skip
    tested(r, "3 Event", c)
    trades = through_worker(s, 16)
    r.check("3 Event", "Worker trades it on replayed real games", trades and all("at halftime" in t.entry_reason for t in trades), "; ".join(f"{t.market_id}: {t.entry_reason}, {t.exit_reason}" for t in trades))  # fmt: skip


def recurring(r: Report, c: Chat) -> None:
    c.say(PROMPTS["recurring"])
    s = c.spec()
    ok = s.schedule is not None and len(s.schedule.days) == 7 and s.universe.league is League.NFL
    ok = ok and levels(s) == [("price_level", "at_least", 0.20), ("price_level", "at_most", 0.30)]
    ok = ok and (s.position_usd, s.risk.max_daily_exposure_usd, s.universe.only_before_start) == (
        20,
        100,
        True,
    )
    r.check("4 Recurring", "Strategy says what the user said", ok, f"{levels(s)}, daily at {s.schedule and s.schedule.time} New York, ${s.position_usd:g}, ${s.risk.max_daily_exposure_usd:g} a day")  # fmt: skip
    tested(r, "4 Recurring", c)
    data = load(KALSHI, SCORES, s, 16)
    days = by_day(replay(s, data)[0].positions(1))
    r.check("4 Recurring", "Worker scans each morning on replayed real games", days and all(t == "09:0" for t, _ in days.values()) and all(x <= 100 for _, x in days.values()), f"bought at 09:0x New York, per day: {({d: round(x, 2) for d, (_, x) in days.items()})}")  # fmt: skip
    small = s.model_copy(update={"risk": s.risk.model_copy(update={"max_daily_exposure_usd": 40})})
    store, sid = replay(small, data)
    used = {d: x for d, (_, x) in by_day(store.positions(sid)).items()}
    skipped = [e.detail for e in store.events(sid, 500) if e.kind == "skipped"]
    r.check("Risk limits", "Stops at the daily exposure cap (set to $40 so that it binds)", skipped and max(used.values()) <= 40, f"spent {({d: round(x, 2) for d, x in used.items()})}, {skipped[:1]}")  # fmt: skip


def worst_moment(trades: Sequence[Position]) -> int:
    """The lowest realized result of any day, at any point during that day."""
    low, day, total = Decimal(0), "", Decimal(0)
    for t in sorted((t for t in trades if t.closed_at), key=lambda t: t.closed_at or 0):
        if trading_day(t.closed_at or 0) != day:
            day, total = trading_day(t.closed_at or 0), Decimal(0)
        total += t.pnl
        low = min(low, total)
    return int(low)


def by_day(positions: Sequence[Position]) -> dict[str, tuple[str, float]]:
    """New York day -> when it bought, to ten minutes, and how much it spent."""
    out: dict[str, tuple[str, float]] = {}
    for p in positions:
        t = datetime.fromtimestamp(p.opened_at, ZoneInfo("America/New_York"))
        out[f"{t:%m-%d}"] = (f"{t:%H:%M}"[:4], out.get(f"{t:%m-%d}", ("", 0.0))[1] + float(p.cost))
    return out


def manage(r: Report, c: Chat, config: Config) -> None:
    """A rule that is true right now, so the worker has to act on live prices."""
    c.say("Buy $20 of the Lakers winning their next game only, if their probability is below 95%. No exits.")
    c.activate()
    d = until(lambda: (x := c.detail())["positions"] and x["positions"][0]["bid"] is not None and x)
    p = d["positions"][0] if d else {}
    r.check("Execution", "Worker buys on live prices within the budget", p and p["cost"] <= 20, f"{p.get('contracts')} {p.get('market')} at {p.get('entry_price')}, cost ${p.get('cost', 0):.2f}")  # fmt: skip

    pid = daemon.running_pid(config)
    os.kill(pid or 0, signal.SIGKILL)
    gone = until(lambda: daemon.running_pid(config) is None, 5)
    daemon.start(config)
    time.sleep(12)
    n = len(c.detail()["positions"])
    r.check(
        "Deployment",
        "Killed and restarted without a second order",
        gone and n == 1,
        f"{n} position after SIGKILL and restart",
    )

    said = c.say("How is my strategy doing? What did it buy and at what price?")
    price = f"{p.get('entry_price', 0):.2f}"
    known = str(p.get("contracts")) in said["message"] and (
        price in said["message"] or price[2:] in said["message"]
    )
    r.check(
        "Management",
        "Reports performance in chat with the real numbers",
        said["action"] == "status" and known,
        said["message"],
    )
    c.say("Pause it.")
    r.check("Management", "Pauses in chat", c.detail()["summary"]["status"] == "paused", "status is paused")
    c.say("OK, resume it.")
    r.check("Management", "Resumes in chat", c.detail()["summary"]["status"] == "active", "status is active")
    no = Chat(c.http, c.store).say("Buy the Lakers whenever a star on the other team gets injured.")
    r.check(
        "Generation", "Says so when an idea is not supported", no["action"] == "unsupported", no["message"]
    )


class WideKalshi(Kalshi):
    """Real history with every spread made six cents wider, so our default limit of five cents stops the entry."""

    def history(self, market: Market, start: int, end: int) -> list[Bar]:
        bars = super().history(market, start, end)
        return [
            replace(
                b,
                bid=b.bid and max(b.bid - Decimal("0.03"), Decimal("0.01")),
                ask=b.ask and min(b.ask + Decimal("0.03"), Decimal("0.99")),
            )
            for b in bars
        ]


def self_repair(r: Report, c: Chat) -> None:
    """The same rule twice. Once the spread limit is our default, once the user asked for it."""
    wide = WideKalshi(HTTP)
    svc = Service(
        SqliteStore(), {wide.venue: wide}, SCORES, CodexCli(), lambda: int(time.time()), SqliteStore
    )
    spec = halftime_spec()
    for ours, said in (
        (True, PROMPTS["event"]),
        (False, PROMPTS["event"] + " Skip it if the spread is over 5 cents."),
    ):
        sid = svc._store.create(spec, said, int(time.time()))
        rounds, now = svc.improve(sid), svc.latest(sid)
        blocked = rounds[0].result.blocked
        if ours:
            same = now.spec.entry == spec.entry and now.spec.exit == spec.exit and now.spec.position_usd == 25
            fixed = len(rounds) > 1 and rounds[-1].result.trades and same
            r.check("Testing", "Finds that a draft can't trade, fixes the limit, tests again (spreads widened on purpose)", bool(blocked) and fixed, f"blocked by {blocked}. Limit {spec.risk.max_spread} to {now.spec.risk.max_spread}, then {len(rounds[-1].result.trades)} trade. " + " ".join(x.explanation for x in rounds if x.explanation))  # fmt: skip
            r.check(
                "Testing",
                "The fix is a draft that waits for approval",
                svc.status(sid).strategy.live_version is None,
                f"version {now.number} is a draft",
            )
        else:
            r.check(
                "Testing",
                "Leaves the limit alone when the user asked for it",
                bool(blocked) and now.spec == spec,
                rounds[0].explanation,
            )

    odd = Chat(c.http, c.store).say(
        "Buy $50 of the Celtics next game when they are under 40%, and stop out if they fall to 55%."
    )
    r.check(
        "Generation",
        "Asks about a contradiction instead of guessing",
        odd["action"] == "clarify",
        odd["questions"],
    )


def polymarket(r: Report, c: Chat) -> None:
    c.say("On Polymarket: " + PROMPTS["price"] + " Every game.")
    s = c.spec()
    r.check(
        "Both venues",
        "Same idea on Polymarket",
        s.universe.venue is Venue.POLYMARKET and s.universe.team == "LAL",
        f"{s.universe.venue}, {s.universe.team}, {levels(s)}",
    )
    tested(r, "Both venues", c)


class RecordedVenue:
    """Finished games played back minute by minute, as if they were live."""

    venue, history_limits = Venue.KALSHI, ""

    def __init__(self, games: list[Replay]):
        self.games, self.now = games, 0

    def open_quotes(self, league: League) -> list[Quote]:
        out = []
        for g in self.games:
            n = bisect_right(g.bars, self.now, key=lambda b: b.ts)
            if n and self.now <= g.final.market.closed_at:
                out.append(Quote(g.final.market, self.now, g.bars[n - 1].bid, g.bars[n - 1].ask))
        return out

    def quote(self, league: League, market_id: str) -> Quote:
        return next(g.final for g in self.games if g.final.market.id == market_id)

    def book(self, market: Any) -> Book:
        x = next(x for x in self.open_quotes(market.league) if x.market.id == market.id)
        return Book([(x.bid, 10**6)] if x.bid else [], [(x.ask, 10**6)] if x.ask else [])  # type: ignore[list-item]

    def history(self, market: Any, start: int, end: int) -> Any:
        g = next(g for g in self.games if g.final.market.id == market.id)
        return [b for b in g.bars if start <= b.ts <= end]


class RecordedScores:
    def __init__(self, venue: RecordedVenue):
        self.venue = venue

    def game(self, market: Any) -> Any:
        g = next(g for g in self.venue.games if g.final.market.event_id == market.event_id)
        return g.game.at(self.venue.now) if g.game else None


def through_worker(spec: StrategySpec, games: int) -> list[Position]:
    data = load(KALSHI, SCORES, spec, games)
    return list(replay(spec, data)[0].positions(1))


def replay(spec: StrategySpec, data: list[Replay]) -> tuple[SqliteStore, int]:
    """The live worker on recorded games: same snapshots, same engine, same store. Only the clock is faster."""
    starts = {d.final.market.event_id: SCORES.history(d.final.market, False) for d in data}
    early = 6 * 3600 if spec.schedule else 1800  # a morning scan needs the morning
    begin = min(g.start for g in starts.values() if g) - early
    venue, store = RecordedVenue(data), SqliteStore()
    sid = store.create(spec, "acceptance", begin)
    store.activate(sid, 1, begin, None)
    worker = Worker(store, {Venue.KALSHI: venue}, RecordedScores(venue), lambda: venue.now)  # type: ignore[dict-item, arg-type]
    for venue.now in range(begin, max(d.final.market.closed_at for d in data) + 180, 60):
        worker.tick()
    return store, sid


def write(r: Report) -> None:
    passed = sum(ok for *_, ok, _ in r.rows)
    lines = [
        "# The brief, part by part", "",
        f"Last run {datetime.now(UTC):%Y-%m-%d %H:%M} UTC with `make acceptance`: {passed} of {len(r.rows)} checks passed.", "",
        "It uses the real model, live Kalshi and Polymarket data, and the real server and worker, with simulated orders in a",
        "throwaway folder. The two rules that need a game in progress also run through the live worker on recorded real games.", "",
        "| Part | Check | Result | Evidence |", "|---|---|---|---|",
    ]  # fmt: skip
    lines += [
        f"| {a} | {b} | {'pass' if ok else '**FAIL**'} | {e} |"
        for a, b, ok, e in sorted(r.rows, key=lambda x: x[0])
    ]
    (ROOT / "docs" / "acceptance.md").write_text("\n".join(lines) + "\n")


def accounts(r: Report, c: Chat, config: Config) -> None:
    part = "Accounts"
    board = c.http.get("/api/board").json()
    both = sum({p["venue"] for p in g["prices"]} == {"kalshi", "polymarket"} for g in board["games"])
    r.check(
        part, "Lists games with prices from both venues", both > 0, f"{both} of {len(board['games'])} games"
    )
    a = c.http.get("/api/account").json()
    r.check(part, "Starts in the paper account", a["kind"] == "paper" and a["ready"], a["kind"])

    demo = Config(config.base, AccountKind.DEMO)
    k = venues(demo)[Venue.KALSHI]
    quotes = [q for q in k.open_quotes(League.NBA) if q.ask]
    r.check(part, "Reads Kalshi's demo exchange", bool(quotes), f"{len(quotes)} NBA contracts with an ask")
    svc = build_service(demo)
    try:
        svc.activate(svc._store.create(halftime_spec(), "x", int(time.time())))
        refused = ""
    except NotAllowed as e:
        refused = str(e)
    r.check(part, "Demo refuses to start without a key", "no API key" in refused, refused)

    pem = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    try:
        KalshiOrders(DEMO, "not-registered", pem).cash()
        answer = "accepted"
    except SourceUnavailable as e:
        answer = str(e)
    r.check(part, "Kalshi's demo exchange refuses an unknown key", "401" in answer, answer)

    cmd = [
        sys.executable,
        "-m",
        daemon.MODULE,
        "--account",
        "live",
        "unlock",
        "--per-order",
        "5",
        "--per-day",
        "20",
    ]
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    locked = p.returncode != 0 and not Config(config.base, AccountKind.LIVE).permit.exists()
    r.check(part, "A script can't unlock real money", locked, p.stderr.strip())


def main() -> int:
    home = Path(tempfile.mkdtemp(prefix="se-acceptance-"))
    os.environ["SE_HOME"] = str(home)
    config, report = Config(home), Report()
    server = subprocess.Popen([sys.executable, "-m", daemon.MODULE, "web", "--port", str(PORT)])
    http = httpx.Client(
        base_url=f"http://127.0.0.1:{PORT}", timeout=240, limits=httpx.Limits(max_keepalive_connections=0)
    )
    try:

        def up() -> bool:
            try:
                return http.get("/api/worker").is_success
            except httpx.TransportError:
                return False

        until(up, 20)

        def part(name: str, run: Callable[[Chat], None]) -> None:
            try:
                run(Chat(http, config.database))
            except Exception as e:  # one broken part must not hide the others
                body = e.response.text if isinstance(e, httpx.HTTPStatusError) else ""
                report.check(name, "Ran to the end", False, f"{e!r} {body}")

        with ThreadPoolExecutor(8) as pool:
            pool.submit(part, "1 Price", lambda c: price_and_edit(report, c))
            pool.submit(part, "2 Momentum", lambda c: momentum(report, c))
            pool.submit(part, "3 Event", lambda c: event(report, c))
            pool.submit(part, "4 Recurring", lambda c: recurring(report, c))
            pool.submit(part, "Testing", lambda c: self_repair(report, c))
            pool.submit(part, "Both venues", lambda c: polymarket(report, c))
            pool.submit(part, "Management", lambda c: manage(report, c, config))
            pool.submit(part, "Accounts", lambda c: accounts(report, c, config))
    finally:
        daemon.stop(config)
        server.terminate()
    write(report)
    return 0 if all(ok for *_, ok, _ in report.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
