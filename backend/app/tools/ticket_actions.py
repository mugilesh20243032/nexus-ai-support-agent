"""MCP client adapter: the agent's only path to side effects. Every call is persisted as a ToolCall row."""
from __future__ import annotations

import json
import time
from typing import Any

from mcp import Client

from ..db.models import ToolCall
from ..db.session import session_scope
from ..shared.errors import AppError
from ..shared.logging import get_logger

log = get_logger("tools")


class ToolExecutionError(AppError):
    def __init__(self, tool: str, message: str, denied: bool = False):
        super().__init__("tool_denied" if denied else "tool_failed", message, 403 if denied else 502)
        self.tool, self.denied = tool, denied


def _parse(result: Any) -> tuple[bool, dict | None, str | None]:
    """CallToolResult -> (ok, structured_result, error_text)."""
    texts = [getattr(c, "text", "") for c in (getattr(result, "content", None) or []) if getattr(c, "text", None)]
    if getattr(result, "is_error", None) or getattr(result, "isError", None):
        return False, None, " ".join(texts)[:500] or "tool reported an error"
    data = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if isinstance(data, dict) and "result" in data and isinstance(data["result"], dict):
        data = data["result"]
    if not isinstance(data, dict):
        try:
            data = json.loads(texts[0]) if texts else {}
        except ValueError:
            data = {"text": " ".join(texts)}
    return True, data, None


class TicketActions:
    """`target` is the MCP server URL in production, or an MCPServer instance for in-process tests."""

    def __init__(self, target: Any, timeout_s: float = 15.0):
        self.target, self.timeout_s = target, timeout_s

    async def call(self, run_id: str, ticket_id: int, tool: str, arguments: dict, approval_id: int | None = None) -> dict:
        t0 = time.perf_counter()
        ok, data, err = False, None, None
        try:
            async with Client(self.target, read_timeout_seconds=self.timeout_s) as c:
                result = await c.call_tool(tool, arguments)
            ok, data, err = _parse(result)
        except Exception as e:  # server down, timeout, protocol error
            err = f"{type(e).__name__}: tool server unreachable"
            log.warning("tool_transport_failed", tool=tool, error_type=type(e).__name__)
        denied = not ok and "DENIED:" in (err or "")
        status = "succeeded" if ok else ("denied" if denied else "failed")
        async with session_scope() as s:
            s.add(ToolCall(run_id=run_id, ticket_id=ticket_id, tool=tool, arguments=arguments, status=status, result=data,
                           error=err, approval_id=approval_id, duration_ms=int((time.perf_counter() - t0) * 1000)))
        if not ok:
            raise ToolExecutionError(tool, err or "tool failed", denied=denied)
        return data or {}
