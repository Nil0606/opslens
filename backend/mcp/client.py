"""MCP tool client wrapper used by LangGraph agents and API routes."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.mcp.server import create_opslens_mcp_server
from backend.services.llm_client import LLMClient

T = TypeVar("T")


class MCPToolExecutionError(RuntimeError):
    """Raised when an MCP tool fails validation or execution."""


def _run_coro_sync(coro: Coroutine[Any, Any, T]) -> T:
    """Execute an async coroutine safely whether or not an event loop is active."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class MCPToolClient:
    """Discovers and invokes OpsLens MCP tools with structured error handling."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.server = create_opslens_mcp_server(
            session_factory=session_factory,
            llm_client=llm_client,
        )

    async def alist_tools(self) -> list[dict[str, Any]]:
        """Discover all available MCP tools."""
        tools = await self.server.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description or "",
                "input_schema": tool.input_schema or {},
            }
            for tool in tools
        ]

    def list_tools(self) -> list[dict[str, Any]]:
        """Synchronous wrapper for MCP tool discovery."""
        return _run_coro_sync(self.alist_tools())

    async def acall_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Invoke a named MCP tool with argument validation and structured error reporting."""
        try:
            result = await self.server.call_tool(name, arguments or {})
        except Exception as exc:
            raise MCPToolExecutionError(f"MCP tool '{name}' failed: {exc}") from exc

        if getattr(result, "is_error", False):
            err_text = " ".join(
                getattr(block, "text", str(block)) for block in (result.content or [])
            ).strip()
            raise MCPToolExecutionError(f"MCP tool '{name}' returned error: {err_text}")

        if not result.content:
            return {}

        raw_text = getattr(result.content[0], "text", "")
        if not raw_text:
            return {}
        try:
            parsed = json.loads(raw_text)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"text": raw_text}

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Synchronous wrapper for MCP tool invocation."""
        return _run_coro_sync(self.acall_tool(name, arguments))
