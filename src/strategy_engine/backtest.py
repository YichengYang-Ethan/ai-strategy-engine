"""Replay settled games, minute by minute, through the live engine."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal

from .broker import Book, Quote
from .engine import Engine
from .kalshi import Kalshi, _price, _ts, team_of
from .spec import StrategySpec
from .store import Store, day

D = Decimal
DEEP = D(1_000_000)


@dataclass
class Result:
    games: int
    minutes: int
    trades: list[dict]
    skipped: list[str]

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
        out.append(
            "  Checks the rules, not the edge: few games, and it assumes the order fits at the quoted price."
        )
        return "\n".join(out)


def load(k: Kalshi, spec: StrategySpec, games: int) -> list[tuple[dict, list[dict]]]:
    settled = [
        m for m in k.markets(spec.universe.league, "settled", 1000) if m.get("result") in ("yes", "no")
    ]
    if spec.universe.team:
        settled = [m for m in settled if team_of(m) == spec.universe.team]
    settled.sort(key=lambda m: m["close_time"], reverse=True)
    events = list(dict.fromkeys(m["event_ticker"] for m in settled))[:games]
    chosen = [m for m in settled if m["event_ticker"] in events]
    with ThreadPoolExecutor(4) as pool:
        data = pool.map(
            lambda m: k.candles(spec.universe.league, m["ticker"], _ts(m["open_time"]), _ts(m["close_time"])),
            chosen,
        )
        return list(zip(chosen, data, strict=True))


def run(spec: StrategySpec, data: list[tuple[dict, list[dict]]], fee_multiplier: D = D(1)) -> Result:
    store = Store()
    next_quote: dict[tuple[str, int], Book] = {}
    ticks: list[Quote] = []
    skipped = []
    for m, candles in data:
        rows = []
        for c in candles:
            bid, ask = _price(c["yes_bid"]["close_dollars"]), _price(c["yes_ask"]["close_dollars"])
            if bid is not None and ask is not None:
                rows.append((c, Quote(m["ticker"], m["event_ticker"], c["end_period_ts"], bid, ask)))
        if not rows:
            skipped.append(m["ticker"])
            continue
        for i, (_, q) in enumerate(rows):
            if i + 1 < len(rows) and rows[i + 1][1].ts - q.ts <= 300:
                after = rows[i + 1][0]
                bid, ask = _price(after["yes_bid"]["open_dollars"]), _price(after["yes_ask"]["open_dollars"])
                next_quote[q.ticker, q.ts] = Book([(bid, DEEP)] if bid else [], [(ask, DEEP)] if ask else [])
            ticks.append(q)
        end = max(_ts(m["close_time"]), rows[-1][1].ts) + 60
        ticks.append(
            Quote(m["ticker"], m["event_ticker"], end, None, None, None, False, D(m["result"] == "yes"))
        )
    ticks.sort(key=lambda q: q.ts)

    # History has no rolling 24h volume, so that one filter can't be replayed.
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
    return Result(len({q.event for q in ticks}), len(ticks), trades, skipped)
