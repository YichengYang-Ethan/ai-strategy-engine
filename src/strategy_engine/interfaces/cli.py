"""se [--account paper|demo|live] web | chat | status | worker | account | add-key | unlock | lock"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import uvicorn

from ..adapters import permit_file
from ..adapters.kalshi_orders import DEMO, KalshiOrders
from ..application.drafting import DraftingError, Turn
from ..application.service import NotAllowed, Service
from ..domain.account import AccountKind, Permit
from ..ports import SourceUnavailable
from . import daemon, render
from .agent_tools import create_server
from .bootstrap import build_board, build_service, now, service_factory
from .config import Config
from .server import refusal, serve
from .web.app import create_app

CONFIRM = "real money"
HELP = (
    "Commands: /preview /backtest /activate /status /log /pause /resume /new /quit. "
    "Anything else goes to the agent."
)


def command(svc: Service, config: Config, sid: int | None, line: str) -> str:
    if line == "/help":
        return HELP
    if sid is None:
        return "No strategy yet. Describe one first."
    match line:
        case "/preview":
            return render.preview(svc.preview(sid))
        case "/backtest":
            return render.improvement(svc.improve(sid))
        case "/activate":
            return f"{render.activation(svc.activate(sid))}\n{daemon.start(config)}"
        case "/status":
            return render.status(svc.status(sid))
        case "/log":
            return render.events(svc.events(sid))
        case "/pause":
            svc.pause(sid)
            return render.status(svc.status(sid))
        case "/resume":
            svc.resume(sid)
            return render.status(svc.status(sid))
        case _:
            return HELP


def talk(
    svc: Service, config: Config, history: list[Turn], sid: int | None, line: str
) -> tuple[str, int | None]:
    history.append(("user", line))
    answer, sid = svc.chat(history, sid)
    text = render.reply(answer)
    if sid and answer.action in ("status", "pause", "resume"):
        text += "\n" + render.status(svc.status(sid))
    if answer.action in ("preview", "backtest"):
        text += "\n" + command(svc, config, sid, f"/{answer.action}")
    history.append(("agent", text))
    return text, sid


def chat(svc: Service, config: Config, sid: int | None) -> None:
    history: list[Turn] = []
    print(HELP)
    while True:
        try:
            line = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if line == "/quit":
            return
        if line == "/new":
            history, sid = [], None
        elif line:
            try:
                if line.startswith("/"):
                    print(command(svc, config, sid, line))
                else:
                    text, sid = talk(svc, config, history, sid, line)
                    print(text)
            except SourceUnavailable as e:
                print(f"A data source is not answering, try again in a moment: {e}")
            except (DraftingError, NotAllowed) as e:
                print(f"Could not do that: {e}")


def add_key(config: Config, file: Path) -> None:
    """Copies the key where only this user can read it, and checks that the exchange accepts it."""
    if config.account is AccountKind.PAPER:
        sys.exit("The paper account needs no key. Use --account demo or --account live.")
    try:
        pem = file.expanduser().read_bytes()
        KalshiOrders(DEMO, "", pem)  # only reads the key, sends nothing
    except OSError:
        sys.exit(f"Can't open {file}. Drag the key file from Finder into the terminal to get its path.")
    except ValueError:
        sys.exit(f"{file} is not a readable private key. Use the file that Kalshi let you download.")
    key_id = input("Key ID (shown next to the key on Kalshi): ").strip()
    if not key_id:
        sys.exit("No Key ID given. Nothing changed.")
    config.home.mkdir(parents=True, exist_ok=True)
    config.key_id.write_text(key_id)
    config.private_key.touch(mode=0o600)
    config.private_key.chmod(0o600)
    config.private_key.write_bytes(pem)
    print(render.account(build_service(config).account()))


def unlock_live(config: Config, permit: Permit) -> None:
    """Only a person at a terminal can do this. No route, no agent action and no script leads here."""
    if config.account is not AccountKind.LIVE:
        sys.exit("Only the live account has a lock. Use: se --account live unlock ...")
    if not sys.stdin.isatty():
        sys.exit("This needs a person at a terminal.")
    print(f"Strategies you activate will spend REAL MONEY on Kalshi, up to ${permit.per_order} per order")
    print(f"and ${permit.per_day} per day, until {datetime.fromtimestamp(permit.until or 0):%d %b %H:%M}.")
    if input(f"Type {CONFIRM!r} to go on: ").strip() != CONFIRM:
        sys.exit("Nothing changed.")
    permit_file.write(config.permit, permit)
    print("Unlocked. To stop new orders: se --account live lock")


def main() -> None:
    p = argparse.ArgumentParser(prog="se", description=__doc__)
    p.add_argument("--account", type=AccountKind, choices=list(AccountKind), help="paper unless given")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("chat", help="describe, test and manage strategies").add_argument("--strategy", type=int)
    sub.add_parser("web", help="open the web chat").add_argument("--port", type=int)
    server = sub.add_parser("serve", help="page and worker on a server, behind SE_PASSWORD")
    server.add_argument("--host", default="0.0.0.0")
    server.add_argument("--port", type=int, default=os.environ.get("PORT"))  # many platforms choose the port
    sub.add_parser("mcp", help="offer the engine as tools to another AI agent, paper or demo only")
    sub.add_parser("status", help="show every strategy")
    sub.add_parser("worker", help="the background process").add_argument(
        "do", choices=["start", "stop", "run"]
    )
    sub.add_parser("account", help="cash, limits, and whether the exchange agrees on what is held")
    add = sub.add_parser("add-key", help="use the private key file that Kalshi gave you")
    add.add_argument("file", type=Path)
    unlock = sub.add_parser("unlock", help="allow real orders for a while, in a terminal only")
    unlock.add_argument("--per-order", type=Decimal, required=True, help="most dollars one order may cost")
    unlock.add_argument("--per-day", type=Decimal, required=True, help="most dollars of new positions a day")
    unlock.add_argument("--hours", type=int, default=12)
    sub.add_parser("lock", help="stop new real orders at once")
    a, config = p.parse_args(), Config.from_env()
    if a.account:
        config = replace(config, account=a.account)
    if a.cmd == "worker":
        if a.do == "run":
            daemon.run(config)
        else:
            print(daemon.start(config) if a.do == "start" else daemon.stop(config))
    elif a.cmd == "web":
        port = a.port or config.port
        print(f"{config.account.title()} account. Open http://127.0.0.1:{port}")
        app = create_app(config, service_factory(config), build_board(config))
        uvicorn.run(app, port=port, log_level="warning")
    elif a.cmd == "serve":
        if why := refusal(config):
            sys.exit(why)
        serve(config, a.host, a.port or config.port)
    elif a.cmd == "mcp":
        if config.account is AccountKind.LIVE:
            sys.exit("Agents can use the paper and demo accounts only.")
        create_server(config, service_factory(config)).run()
    elif a.cmd == "status":
        for s in build_service(config).all_status():
            print(render.status(s))
        print(f"Worker: {'running' if daemon.running_pid(config) else 'stopped'}")
    elif a.cmd == "account":
        print(render.account(build_service(config).account()))
    elif a.cmd == "add-key":
        add_key(config, a.file)
    elif a.cmd == "unlock":
        unlock_live(config, Permit(a.per_order, a.per_day, now() + a.hours * 3600))
    elif a.cmd == "lock":
        permit_file.remove(config.permit)
        print("Locked. Nothing new will be bought. Open positions still follow their exits.")
    else:
        chat(build_service(config), config, a.strategy)


if __name__ == "__main__":
    main()
