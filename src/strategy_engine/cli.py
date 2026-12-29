"""se chat | status | worker"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
from pathlib import Path

import httpx

from .agent import AgentError
from .kalshi import Kalshi
from .service import Service
from .store import Store

HOME = Path(os.environ.get("SE_HOME", Path.home() / ".ai-strategy-engine"))
DB, PID, LOG = HOME / "state.db", HOME / "worker.pid", HOME / "worker.log"
HELP = "Commands: /preview /backtest /activate /status /log /pause /resume /new /quit. Anything else goes to the agent."


def worker_pid() -> int | None:
    try:
        pid = int(PID.read_text())
        cmd = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, check=False
        ).stdout
        return pid if "strategy_engine.cli" in cmd else None
    except (OSError, ValueError):
        return None


def start_worker() -> str:
    if pid := worker_pid():
        return f"Worker already running (pid {pid})."
    with LOG.open("a") as f:
        p = subprocess.Popen(
            [sys.executable, "-m", "strategy_engine.cli", "worker", "run"],
            stdout=f,
            stderr=f,
            start_new_session=True,
        )
    PID.write_text(str(p.pid))
    return f"Worker started (pid {p.pid}). It keeps running after this chat closes."


def stop_worker() -> str:
    if pid := worker_pid():
        os.kill(pid, signal.SIGTERM)
        PID.unlink()
        return f"Worker stopped (pid {pid})."
    return "Worker is not running."


def command(svc: Service, sid: int | None, line: str) -> str:
    if line == "/help":
        return HELP
    if sid is None:
        return "No strategy yet. Describe one first."
    if line == "/preview":
        return svc.preview(sid)
    if line == "/backtest":
        return svc.backtest(sid).text()
    if line == "/activate":
        return f"{svc.activate(sid)}\n{start_worker()}"
    if line == "/status":
        return svc.status(sid)
    if line == "/log":
        return "\n".join(f"  {e['kind']}: {e['detail']}" for e in svc.store.events(sid))
    if line in ("/pause", "/resume"):
        getattr(svc, line[1:])(sid)
        return svc.status(sid)
    return HELP


def chat(svc: Service, sid: int | None) -> None:
    history: list[tuple[str, str]] = []
    print(HELP)
    while True:
        try:
            line = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            return print()
        if not line:
            continue
        if line == "/quit":
            return
        if line == "/new":
            history, sid = [], None
            continue
        try:
            if line.startswith("/"):
                print(command(svc, sid, line))
                continue
            history.append(("user", line))
            reply, sid = svc.chat(history, sid)
            text = [reply.message, *(f"  {i}. {q}" for i, q in enumerate(reply.questions, 1))]
            if reply.action == "draft":
                text += ["", reply.spec.describe(), *(f"  Assumed  {a}" for a in reply.assumptions)]
                text += [
                    "",
                    "This is a draft. /preview shows what it would buy now, /backtest tests it, /activate starts it in simulation.",
                ]
            if reply.action in ("status", "pause", "resume"):
                text.append(svc.status(sid))
            print("\n".join(text))
            history.append(("agent", "\n".join(text)))
        except httpx.HTTPError as e:
            print(f"Market data is not available right now, try again in a moment: {e}")
        except (AgentError, ValueError) as e:
            print(f"Could not do that: {e}")


def main() -> None:
    p = argparse.ArgumentParser(prog="se", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("chat").add_argument("--strategy", type=int)
    sub.add_parser("status")
    sub.add_parser("worker").add_argument("do", choices=["start", "stop", "run"])
    a = p.parse_args()
    HOME.mkdir(parents=True, exist_ok=True)
    if a.cmd == "worker":
        if a.do == "run":
            from .worker import run

            return run(str(DB))
        return print(start_worker() if a.do == "start" else stop_worker())
    svc = Service(Store(str(DB)), Kalshi(cache=HOME / "candles"))
    if a.cmd == "status":
        for s in svc.store.strategies():
            print(svc.status(s["id"]))
        return print(f"Worker: {'running' if worker_pid() else 'stopped'}")
    chat(svc, a.strategy)


if __name__ == "__main__":
    main()
