"""The functions every front end calls: command line now, web chat and agent tools later."""

from __future__ import annotations

import time
from decimal import Decimal

from . import agent, backtest
from .kalshi import Kalshi, select, teams
from .spec import SERIES, StrategySpec
from .store import Store

D = Decimal


class Service:
    def __init__(self, store: Store, kalshi: Kalshi | None = None, ask: agent.Ask = agent.codex):
        self.store, self.k, self.ask = store, kalshi or Kalshi(), ask
        self._teams: dict[str, dict[str, str]] | None = None

    def chat(self, history: list[tuple[str, str]], sid: int | None) -> tuple[agent.Reply, int | None]:
        """Returns the reply and the strategy it is about. A draft is saved but never activated."""
        if self._teams is None:
            self._teams = {lg: teams(self.k.markets(lg)) for lg in SERIES}
        current = self.store.dump_spec(sid) if sid else None
        reply = agent.respond(history, current, self._teams, self.ask)
        now, said = int(time.time()), history[-1][1]
        if reply.action == "draft":
            if sid:
                self.store.revise(sid, reply.spec, said, now)
            else:
                sid = self.store.create(reply.spec, said, now)
        elif reply.action == "pause":
            self.pause(sid)
        elif reply.action == "resume":
            self.resume(sid)
        return reply, sid

    def spec(self, sid: int) -> StrategySpec:
        return StrategySpec.model_validate_json(self.store.latest(sid)["spec"])

    def targets(self, sid: int) -> list[dict]:
        spec = self.spec(sid)
        return select(self.k.markets(spec.universe.league), spec.universe)

    def backtest(self, sid: int, games: int = 7) -> backtest.Result:
        spec = self.spec(sid)
        return backtest.run(
            spec, backtest.load(self.k, spec, games), self.k.fee_multiplier(spec.universe.league)
        )

    def activate(self, sid: int) -> str:
        spec, found = self.spec(sid), self.targets(sid)
        if not found:
            raise ValueError("no open market matches this strategy right now")
        pinned = found[0]["event_ticker"] if spec.universe.scope == "next_game" else None
        version = self.store.latest(sid)["version"]
        self.store.activate(sid, version, int(time.time()), pinned)
        return f"Strategy {sid} version {version} is active in simulation, watching {len(found)} market(s)."

    def pause(self, sid: int) -> None:
        if self.store.strategy(sid)["status"] != "active":
            raise ValueError("only an active strategy can be paused")
        self.store.set_status(sid, "paused", int(time.time()), "paused by user")

    def resume(self, sid: int) -> None:
        if self.store.strategy(sid)["status"] != "paused":
            raise ValueError("only a paused strategy can be resumed")
        self.store.set_status(sid, "active", int(time.time()), "resumed by user")

    def status(self, sid: int) -> str:
        s, now = self.store.strategy(sid), int(time.time())
        live = s["live_version"]
        out = [f"Strategy {sid}: {s['status']}" + (f", version {live}" if live else ", never activated")]
        if s["reason"]:
            out[0] += f" ({s['reason']})"
        if live and self.store.pending_edit(sid):
            out.append(f"  Version {self.store.latest(sid)['version']} is a draft and waits for activation")
        for p in self.store.positions(sid):
            cost, back = D(p["cost"]), D(p["proceeds"])
            if p["closed"]:
                out.append(f"  Closed {p['bought']} {p['ticker']}: P&L ${back - cost:+.2f}, {p['reason']}")
            else:
                out.append(
                    f"  Open   {p['qty']} {p['ticker']} at {D(p['entry_price']):.2f}, cost ${cost:.2f}"
                )
        out.append(f"  Realized today ${self.store.realized_today(sid, now):+.2f}")
        return "\n".join(out)
