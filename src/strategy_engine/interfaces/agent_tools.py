"""The same engine as tools for another AI agent, over the Model Context Protocol. Start it with `se mcp`.

An agent can write, test, read, pause and resume. It can't approve: that stays with a person on the page.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from ..application.drafting import DraftingError
from ..application.service import Service
from ..ports import SourceUnavailable
from .config import Config
from .web import views

INSTRUCTIONS = """Turns trading ideas about NBA and NFL winners into strategies on Kalshi and Polymarket.
Order of work: draft_strategy, then preview_strategy and test_strategy, then show the user the rules, the assumptions
and the result. You can't approve a strategy. Ask the user to do that on the page at {page}.
A test covers a few games. It shows that the rules run as meant, not that the idea makes money."""

READS = ToolAnnotations(read_only_hint=True)
WRITES = ToolAnnotations(read_only_hint=False, destructive_hint=False)
StrategyId = Annotated[int, Field(description="The id from draft_strategy or list_strategies")]


def create_server(config: Config, make_service: Callable[[], Service]) -> MCPServer:
    page = f"http://127.0.0.1:{config.port}"
    server = MCPServer("ai-strategy-engine", instructions=INSTRUCTIONS.format(page=page), log_level="WARNING")

    @contextmanager
    def service() -> Iterator[Service]:
        """One per call, like the web server. Problems go back to the agent in words it can act on."""
        svc = make_service()
        try:
            yield svc
        except SourceUnavailable as e:
            raise ToolError(f"A data source is not answering. Try again in a moment. ({e})") from e
        except DraftingError as e:
            raise ToolError(f"Could not turn that into a strategy. Say it another way. ({e})") from e
        except ValueError as e:  # NotAllowed, and an unknown strategy id
            raise ToolError(f"Could not do that: {e}") from e
        finally:
            svc.close()

    @server.tool(annotations=WRITES)
    def draft_strategy(
        idea: Annotated[str, Field(max_length=4000, description="The user's own words, numbers included")],
        strategy_id: Annotated[int | None, Field(description="Give it to change that strategy")] = None,
    ) -> views.ReplyView:
        """Turn an idea into a draft, or change a strategy. Nothing runs until a person approves it.

        If `questions` comes back, ask the user, then call again with the idea and the answers in one text.
        """
        with service() as svc:
            return views.reply(*svc.chat([("user", idea)], strategy_id))

    @server.tool(annotations=READS)
    def list_strategies() -> list[views.StrategyView]:
        """Every strategy with its status and profit or loss."""
        with service() as svc:
            return [views.strategy(s) for s in svc.all_status()]

    @server.tool(annotations=READS)
    def get_strategy(strategy_id: StrategyId) -> views.StrategyDetail:
        """Rules, positions, the reason for every trade, and the log."""
        with service() as svc:
            return views.show(svc, strategy_id)

    @server.tool(annotations=READS)
    def preview_strategy(strategy_id: StrategyId) -> views.PreviewView:
        """Which open markets the newest version matches, and what it would buy right now. Buys nothing."""
        with service() as svc:
            return views.preview(svc.preview(strategy_id))

    @server.tool(annotations=WRITES)
    def test_strategy(strategy_id: StrategyId) -> list[views.BacktestView]:
        """Replay the newest version on finished games, with fees.

        If a limit the user never gave kept it from trading, a new draft with that limit changed is tested too.
        """
        with service() as svc:
            return [views.backtest(r) for r in svc.improve(strategy_id)]

    @server.tool(annotations=WRITES)
    def pause_strategy(strategy_id: StrategyId) -> views.StrategyDetail:
        """Stop new entries. Open positions still follow their exits."""
        with service() as svc:
            svc.pause(strategy_id)
            return views.show(svc, strategy_id)

    @server.tool(annotations=WRITES)
    def resume_strategy(strategy_id: StrategyId) -> views.StrategyDetail:
        """Let a paused strategy enter again, in the version a person approved. Only when the user asks."""
        with service() as svc:
            svc.resume(strategy_id)
            return views.show(svc, strategy_id)

    return server
