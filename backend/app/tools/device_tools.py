"""MCP client for the NEXUS device tools. The API never touches a device directly: every read and every action goes through
the MCP server, which re-validates scope and authorization. Calls made inside a workflow run are also logged as tool_calls."""

from __future__ import annotations

import time
from typing import Any

from mcp import Client

from ..db.models import ToolCall
from ..db.session import session_scope
from ..shared.logging import get_logger
from .ticket_actions import ToolExecutionError, _parse

log = get_logger("device_tools")

READ_TOOLS = {
    "inventory": "get_device_inventory",
    "health": "get_device_health",
    "processes": "get_process_status",
    "network": "check_network",
    "dns": "check_dns",
    "services": "check_service_status",
    "disk": "get_disk_usage",
    "security": "get_security_posture",
    "updates": "get_update_status",
}
STANDARD_CHECKS = ("inventory", "health", "processes", "network", "disk", "security", "updates", "services")


class DeviceToolError(ToolExecutionError):
    """`offline` lets the workflow tell 'device unreachable' from other failures."""

    @property
    def offline(self) -> bool:
        return "device_offline" in self.message

    @property
    def unavailable(self) -> bool:
        return "unreachable" in self.message


class DeviceTools:
    def __init__(self, target: Any, timeout_s: float = 15.0):
        self.target, self.timeout_s = target, timeout_s

    async def call(
        self, tool: str, arguments: dict[str, Any], *, run_id: str | None = None, ticket_id: int | None = None, approval_id: int | None = None
    ) -> dict:
        t0 = time.perf_counter()
        ok, data, err = False, None, None
        try:
            async with Client(self.target, read_timeout_seconds=self.timeout_s) as c:
                result = await c.call_tool(tool, arguments)
            ok, data, err = _parse(result)
        except Exception as e:  # server down, timeout, protocol error
            err = f"{type(e).__name__}: tool server unreachable"
            log.warning("device_tool_transport_failed", tool=tool, error_type=type(e).__name__)
        denied = not ok and "DENIED:" in (err or "")
        if run_id and ticket_id:
            async with session_scope() as s:
                s.add(
                    ToolCall(
                        run_id=run_id,
                        ticket_id=ticket_id,
                        tool=tool[:40],
                        arguments=_loggable(arguments),
                        status="succeeded" if ok else ("denied" if denied else "failed"),
                        result=_small(data),
                        error=err,
                        approval_id=approval_id,
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                    )
                )
        if not ok:
            raise DeviceToolError(tool, err or "tool failed", denied=denied)
        return data or {}

    async def read(
        self,
        section: str,
        organization_id: str,
        device_id: str,
        *,
        run_id: str | None = None,
        ticket_id: int | None = None,
        incident_id: str | None = None,
        names: list[str] | None = None,
    ) -> dict:
        args: dict[str, Any] = {"organization_id": organization_id, "device_id": device_id}
        if run_id:
            args["run_id"] = run_id
        if incident_id:
            args["incident_id"] = incident_id
        if names:
            args["names"] = names
        return await self.call(READ_TOOLS[section], args, run_id=run_id, ticket_id=ticket_id)


def _loggable(args: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in args.items() if k not in ("organization_id",)}


def _small(data: dict | None) -> dict | None:
    """Tool results go to the run log; keep big payloads (process lists) out of it: they are stored as device_diagnostics."""
    if not data:
        return data
    return {k: v for k, v in data.items() if k != "data"} | ({"summary": "see device_diagnostics"} if "data" in data else {})
