"""se chat | status | worker"""

from __future__ import annotations

import argparse

from ..application.drafting import DraftingError, Turn
from ..application.service import NotAllowed, Service
from ..ports import SourceUnavailable
from . import daemon, render
from .bootstrap import build_service
from .config import Config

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
            return render.backtest(svc.backtest(sid))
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


def talk(svc: Service, history: list[Turn], sid: int | None, line: str) -> tuple[str, int | None]:
    history.append(("user", line))
    answer, sid = svc.chat(history, sid)
    text = render.reply(answer)
    if sid and answer.action in ("status", "pause", "resume"):
        text += "\n" + render.status(svc.status(sid))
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
                    text, sid = talk(svc, history, sid, line)
                    print(text)
            except SourceUnavailable as e:
                print(f"A data source is not answering, try again in a moment: {e}")
            except (DraftingError, NotAllowed) as e:
                print(f"Could not do that: {e}")


def main() -> None:
    p = argparse.ArgumentParser(prog="se", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("chat", help="describe, test and manage strategies").add_argument("--strategy", type=int)
    sub.add_parser("status", help="show every strategy")
    sub.add_parser("worker", help="the background process").add_argument(
        "do", choices=["start", "stop", "run"]
    )
    a, config = p.parse_args(), Config.from_env()
    if a.cmd == "worker":
        if a.do == "run":
            daemon.run(config)
        else:
            print(daemon.start(config) if a.do == "start" else daemon.stop(config))
    elif a.cmd == "status":
        for s in build_service(config).all_status():
            print(render.status(s))
        print(f"Worker: {'running' if daemon.running_pid(config) else 'stopped'}")
    else:
        chat(build_service(config), config, a.strategy)


if __name__ == "__main__":
    main()
