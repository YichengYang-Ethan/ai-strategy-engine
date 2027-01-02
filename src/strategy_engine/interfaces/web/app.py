"""HTTP routes. Each one calls a single Service method and turns the answer into a view."""

from __future__ import annotations

from base64 import b64decode
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ...adapters import permit_file
from ...application.board import Board
from ...application.drafting import DraftingError
from ...application.service import NotAllowed, Service
from ...domain.records import StrategyStatus
from ...ports import SourceUnavailable
from .. import daemon
from ..config import Config
from . import views

Next = Callable[[Request], Awaitable[Response]]
HEALTH = "/healthz"
PAGE_FOLDER = Path(__file__).parents[4] / "web" / "dist"


class Said(BaseModel):
    who: Literal["user", "agent"]
    text: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    turns: list[Said] = Field(min_length=1, max_length=50)
    strategy_id: int | None = None


def _service(request: Request) -> Iterator[Service]:
    """One service per request, so two requests never share a SQLite connection."""
    svc: Service = request.app.state.make_service()
    try:
        yield svc
    finally:
        svc.close()


Svc = Annotated[Service, Depends(_service)]
router = APIRouter(prefix="/api")


@router.get("/strategies")
def strategies(svc: Svc) -> list[views.StrategyView]:
    return [views.strategy(s) for s in reversed(svc.all_status())]


@router.get("/strategies/{sid}")
def strategy(svc: Svc, sid: int) -> views.StrategyDetail:
    return views.show(svc, sid)


@router.post("/chat")
def chat(svc: Svc, body: ChatRequest) -> views.ReplyView:
    return views.reply(*svc.chat([(t.who, t.text) for t in body.turns], body.strategy_id))


@router.post("/strategies/{sid}/preview")
def preview(svc: Svc, sid: int) -> views.PreviewView:
    return views.preview(svc.preview(sid))


@router.post("/strategies/{sid}/backtest")
def backtest(svc: Svc, sid: int) -> list[views.BacktestView]:
    return [views.backtest(r) for r in svc.improve(sid)]


@router.post("/strategies/{sid}/activate")
def activate(request: Request, svc: Svc, sid: int, version: int) -> views.StrategyDetail:
    """The caller names the version it showed, so nobody approves a draft they have not seen."""
    if version != svc.latest(sid).number:
        raise NotAllowed("a newer draft exists, read it before activating")
    svc.activate(sid)
    daemon.start(request.app.state.config)
    return views.show(svc, sid)


@router.post("/strategies/{sid}/{action}")
def switch(request: Request, svc: Svc, sid: int, action: Literal["pause", "resume"]) -> views.StrategyDetail:
    (svc.pause if action == "pause" else svc.resume)(sid)
    if svc.status(sid).strategy.status is StrategyStatus.ACTIVE:
        daemon.start(request.app.state.config)
    return views.show(svc, sid)


@router.get("/worker")
def worker(request: Request) -> views.WorkerView:
    return views.WorkerView(running=daemon.running_pid(request.app.state.config) is not None)


@router.get("/account")
def account(svc: Svc) -> views.AccountView:
    return views.account(svc.account())


@router.post("/account/lock")
def lock(request: Request, svc: Svc) -> views.AccountView:
    """Stops new orders. The page can only lock. Unlocking needs a person at a terminal."""
    permit_file.remove(request.app.state.config.permit)
    return views.account(svc.account())


@router.get("/overview")
def overview(request: Request, svc: Svc) -> views.OverviewView:
    running = daemon.running_pid(request.app.state.config) is not None
    return views.overview(svc.now(), svc.all_status(), svc.heartbeat(), running, svc.exit_prices)


@router.get("/board")
def board(request: Request) -> views.BoardResponse:
    return views.board(request.app.state.board.view())


@router.get("/strategies/{sid}/chart")
def chart(svc: Svc, sid: int, market: str, start: int, end: int) -> list[views.Point]:
    """Midpoints around one trade."""
    return [views.Point(ts=t, value=float(p)) for t, p in svc.chart(sid, market, start, end)]


def create_app(
    config: Config,
    make_service: Callable[[], Service],
    board: Board,
    page: Path = PAGE_FOLDER,
    password: str = "",
) -> FastAPI:
    """With a password it can be reached under any name. Without one only this computer gets in."""
    app = FastAPI(title="AI Strategy Engine")
    app.state.config, app.state.make_service, app.state.board = config, make_service, board
    # Other sites open in the same browser can reach localhost. These checks keep them out.
    app.middleware("http")(_only_from_our_page)
    if password:
        app.middleware("http")(_with_password(password))
    else:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(SourceUnavailable)
    def unavailable(_: Request, e: Exception) -> JSONResponse:
        return JSONResponse({"detail": f"A data source is not answering. Try again in a moment. ({e})"}, 503)

    @app.exception_handler(ValueError)  # NotAllowed, and an unknown strategy id
    def refused(_: Request, e: Exception) -> JSONResponse:
        return JSONResponse({"detail": f"Could not do that: {e}"}, 409)

    @app.exception_handler(DraftingError)
    def no_answer(_: Request, e: Exception) -> JSONResponse:
        return JSONResponse(
            {"detail": f"The agent could not finish that. Try saying it another way. ({e})"}, 502
        )

    @app.get(HEALTH, include_in_schema=False)
    def health(svc: Svc) -> JSONResponse:
        """For the platform. A venue that is down is not our failure, so only a missing worker counts."""
        running, beat = daemon.running_pid(config) is not None, svc.heartbeat()
        body = {"worker": running, "seconds_since_last_pass": svc.now() - beat.ts if beat else None}
        return JSONResponse(body, 200 if running else 503)

    app.include_router(router)
    if page.exists():
        app.mount("/", StaticFiles(directory=page, html=True))
    return app


def _with_password(password: str) -> Callable[[Request, Next], Awaitable[Response]]:
    """The browser asks for it once and sends it along. Any user name will do."""

    async def check(request: Request, call_next: Next) -> Response:
        kind, _, sent = request.headers.get("authorization", "").partition(" ")
        try:
            given = b64decode(sent, validate=True).partition(b":")[2] if kind.lower() == "basic" else b""
        except ValueError:
            given = b""
        if request.url.path == HEALTH or compare_digest(given, password.encode()):
            return await call_next(request)
        return Response("Password needed", 401, {"WWW-Authenticate": 'Basic realm="AI Strategy Engine"'})

    return check


async def _only_from_our_page(request: Request, call_next: Next) -> Response:
    """Browsers say where a request came from. Refuse changes that another site asked for."""
    source = request.headers.get("sec-fetch-site", "none")
    if request.method != "GET" and source not in ("same-origin", "none"):
        return JSONResponse({"detail": "Refused: this request came from another site"}, 403)
    return await call_next(request)
