"""Replay settled games, minute by minute, through the live engine."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from decimal import Decimal

from .broker import Book, Quote
from .engine import Engine, since_scan
from .feed import event_teams, last_mid
from .kalshi import Kalshi, _price, _ts, team_of
from .scores import History, Scores
from .spec import StrategySpec
from .store import Store, day

D = Decimal
DEEP = D(1_000_000)
Row = tuple[dict, list[dict], History | None]


@dataclass
class Result:
    games: int
    minutes: int
    trades: list[dict]
    skipped: list[str]
    volume_ignored: bool = False

    @property
    def pnl(self) -> D:
        return sum((t["pnl"] for t in self.trades), D(0))

    def text(self) -> str:
        out = [f"Backtest on {self.games} settled games, {self.minutes:,} minute quotes"]
        for t in self.trades:
            out.append(
                f"  {t['ticker']}: {t['qty']} at {t['entry']:.2f}, {t['reason']}, P&L ${t['pnl']:+.2f}"
            )
        wins = sum(t["pnl"] > 0 for t in self.trades)
        out.append(f"  {len(self.trades)} trades, {wins} winners, total ${self.pnl:+.2f} after fees")
        if self.skipped:
            out.append(f"  No usable history for {', '.join(self.skipped)}")
        if self.volume_ignored:
            out.append("  The 24h volume limit was not applied: Kalshi's history does not include it.")
        out.append(
            "  Checks the rules, not the edge: few games, and it assumes the order fits at the quoted price."
        )
        return "\n".join(out)


def load(k: Kalshi, spec: StrategySpec, games: int, scores: Scores | None = None) -> list[Row]:
    settled = [
        m for m in k.markets(spec.universe.league, "settled", 1000) if m.get("result") in ("yes", "no")
    ]
    teams = event_teams(settled)
    if spec.universe.team:
        settled = [m for m in settled if team_of(m) == spec.universe.team]
    settled.sort(key=lambda m: m["close_time"], reverse=True)
    events = list(dict.fromkeys(m["event_ticker"] for m in settled))[:games]
    chosen = [m for m in settled if m["event_ticker"] in events]
    with ThreadPoolExecutor(4) as pool:
        data = pool.map(lambda m: k.finished_candles(spec.universe.league, m), chosen)
        data = list(data)
        past: dict[str, History | None] = dict.fromkeys(events)
        if spec.needs_game:
            feed = scores or Scores()
            found = pool.map(
                lambda e: feed.history(spec.universe.league, e, teams[e], spec.needs_halftime), events
            )
            past = dict(zip(events, found, strict=True))
    return [(m, c, past[m["event_ticker"]]) for m, c in zip(chosen, data, strict=True)]


def scan_ticks(spec: StrategySpec, quotes: list[Quote]) -> list[Quote]:
    """History skips minutes in which nothing changed, so carry the last quote (up to an hour) to scan time."""
    out, seen = [], {q.ts for q in quotes}
    for q, after in zip(quotes, quotes[1:], strict=False):
        late = since_scan(spec.schedule, q.ts)
        if late is None or not -3600 <= late < 0:
            continue
        at = q.ts - late
        if after.ts > at and at not in seen:
            out.append(replace(q, ts=at, game=None))
    return out


def run(spec: StrategySpec, data: list[Row], fee_multiplier: D = D(1)) -> Result:
    store = Store()
    next_quote: dict[tuple[str, int], Book] = {}
    ticks: list[Quote] = []
    skipped = []
    for m, candles, past in data:
        rows = []
        for c in candles:
            bid, ask = _price(c["yes_bid"]["close_dollars"]), _price(c["yes_ask"]["close_dollars"])
            if bid is not None and ask is not None:
                rows.append((c, Quote(m["ticker"], m["event_ticker"], c["end_period_ts"], bid, ask)))
        if not rows or (spec.needs_game and past is None) or (spec.needs_halftime and not past.half_start):
            skipped.append(m["ticker"])
            continue
        for i, (_, q) in enumerate(rows):
            if i + 1 < len(rows) and rows[i + 1][1].ts - q.ts <= 300:
                after = rows[i + 1][0]
                bid, ask = _price(after["yes_bid"]["open_dollars"]), _price(after["yes_ask"]["open_dollars"])
                next_quote[q.ticker, q.ts] = Book([(bid, DEEP)] if bid else [], [(ask, DEEP)] if ask else [])
        quotes = [q for _, q in rows]
        if spec.schedule:
            carried = scan_ticks(spec, quotes)
            for q in carried:
                soon = next((x for x in quotes if q.ts < x.ts <= q.ts + 300), q)
                next_quote[q.ticker, q.ts] = Book([(soon.bid, DEEP)], [(soon.ask, DEEP)])
            quotes += carried
        if past:
            pre = last_mid(candles, past.start) if spec.needs_pregame else None
            quotes = [
                replace(q, game=past.at(q.ts), pregame=pre if q.ts >= past.start else None) for q in quotes
            ]
        ticks += quotes
        end = max(_ts(m["close_time"]), rows[-1][1].ts) + 60
        ticks.append(
            Quote(m["ticker"], m["event_ticker"], end, None, None, None, False, D(m["result"] == "yes"))
        )
    ticks.sort(key=lambda q: (q.ts, q.game.start if q.game else 0, q.ticker))

    # History has no rolling 24h volume, so that one filter can't be replayed.
    no_volume = spec.risk.min_volume_24h is not None
    spec = spec.model_copy(update={"risk": spec.risk.model_copy(update={"min_volume_24h": None})})
    sid = store.create(spec, "backtest", 0)
    store.activate(sid, 1, 0, None)
    engine = Engine(store, lambda q: next_quote.get((q.ticker, q.ts)), fee_multiplier)
    paused_on = None
    for q in ticks:
        engine.observe(q)
        if store.strategy(sid)["status"] == "paused":
            paused_on = paused_on or day(q.ts)
            if day(q.ts) != paused_on:  # assume the user resumes the next day
                store.set_status(sid, "active", q.ts, "new day")
                paused_on = None
        engine.step(sid, 1, spec, q, entries_on=store.strategy(sid)["status"] == "active")
    trades = [
        {
            "ticker": p["ticker"],
            "qty": p["bought"],
            "entry": D(p["entry_price"]),
            "opened": p["opened"],
            "closed": p["closed"],
            "reason": p["reason"],
            "pnl": D(p["proceeds"]) - D(p["cost"]),
        }
        for p in store.positions(sid)
    ]
    return Result(len({q.event for q in ticks}), len(ticks), trades, skipped, no_volume)
