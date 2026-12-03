"""MCP server exposing the only three ticket actions the agent can take.

Defence in depth: `close_ticket` and `send_customer_reply` re-verify an *approved, unused* approval record in Postgres
for exactly this ticket and action. A misbehaving agent (or anyone calling this server directly) cannot perform a
sensitive action without a human decision. The reply text comes from the approval record, not from the caller, so the
approved text is exactly what is sent. Nothing is ever really emailed: replies go to the outbox table.
"""
from __future__ import annotations

import os
from datetime import UTC, datetime

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import select

from ..db.models import Approval, OutboxMessage, Ticket
from ..db.session import session_scope
from ..services import audit

ESCALATION_TEAMS = {"tier2", "engineering", "security", "billing_ops"}

mcp = MCPServer(name="support-ticket-actions",
                instructions="Ticket actions for the support agent. Sensitive actions require a recorded human approval.")

# Demo/e2e only: when enabled, a ticket whose body contains "#fault:<tool>" fails that tool once per approval,
# so the UI's failure + retry path can be shown with a real tool error. Off by default.
_FAULTS_ENABLED = os.getenv("FAULT_INJECTION_ENABLED", "false").lower() == "true"
_faulted: set[tuple[str, int]] = set()


class ToolDenied(ToolError):
    """Policy refusal. MCP passes ToolError messages through to the client; the DENIED: prefix lets the agent tell a
    refusal (don't retry) from an operational failure (retryable)."""

    def __init__(self, message: str):
        super().__init__(f"DENIED: {message}")


async def _approved(s, ticket_id: int, approval_id: int, action: str) -> Approval:
    appr = await s.get(Approval, approval_id, with_for_update=True)
    if appr is None or appr.ticket_id != ticket_id or appr.action != action:
        raise ToolDenied(f"no approval {approval_id} for {action} on ticket {ticket_id}")
    if appr.status == "consumed":
        raise ToolDenied(f"approval {approval_id} was already used")
    if appr.status != "approved":
        raise ToolDenied(f"approval {approval_id} is {appr.status}, not approved")
    return appr


def _maybe_fault(tool: str, ticket: Ticket, approval_id: int) -> None:
    if _FAULTS_ENABLED and f"#fault:{tool}" in ticket.body and (tool, approval_id) not in _faulted:
        _faulted.add((tool, approval_id))
        raise ToolError(f"FAILED: simulated {tool} outage (fault injection)")


@mcp.tool(description="Close a ticket. Requires an approved approval_id for action close_ticket on this ticket.")
async def close_ticket(ticket_id: int, approval_id: int, resolution_note: str = "") -> dict:
    async with session_scope() as s:
        appr = await _approved(s, ticket_id, approval_id, "close_ticket")
        ticket = await s.get(Ticket, ticket_id, with_for_update=True)
        if ticket is None:
            raise ToolDenied(f"ticket {ticket_id} not found")
        _maybe_fault("close_ticket", ticket, approval_id)
        ticket.status = "closed"
        appr.status, appr.consumed_at = "consumed", datetime.now(UTC)
        await audit.record(s, ticket_id, "tool_executed", "tool:close_ticket",
                           {"approval_id": approval_id, "resolution_note": resolution_note[:500]}, run_id=appr.run_id)
        return {"ok": True, "ticket_id": ticket_id, "status": "closed"}


@mcp.tool(description="Send the approved reply to the customer (simulated outbox). Requires an approved approval_id.")
async def send_customer_reply(ticket_id: int, approval_id: int) -> dict:
    async with session_scope() as s:
        appr = await _approved(s, ticket_id, approval_id, "send_customer_reply")
        ticket = await s.get(Ticket, ticket_id, with_for_update=True)
        if ticket is None:
            raise ToolDenied(f"ticket {ticket_id} not found")
        _maybe_fault("send_customer_reply", ticket, approval_id)
        body = str(appr.payload.get("customer_reply", ""))
        msg = OutboxMessage(ticket_id=ticket_id, approval_id=approval_id, to_address=ticket.customer_email,
                            subject=f"Re: {ticket.subject}"[:250], body=body)
        s.add(msg)
        ticket.status = "resolved"
        appr.status, appr.consumed_at = "consumed", datetime.now(UTC)
        await s.flush()
        await audit.record(s, ticket_id, "tool_executed", "tool:send_customer_reply",
                           {"approval_id": approval_id, "outbox_id": msg.id}, run_id=appr.run_id)
        return {"ok": True, "ticket_id": ticket_id, "status": "resolved", "outbox_id": msg.id}


@mcp.tool(description="Escalate a ticket to an internal team (tier2, engineering, security, billing_ops). Internal only.")
async def escalate_ticket(ticket_id: int, team: str, reason: str) -> dict:
    if team not in ESCALATION_TEAMS:
        raise ToolDenied(f"unknown escalation team {team!r}")
    async with session_scope() as s:
        ticket = (await s.execute(select(Ticket).where(Ticket.id == ticket_id).with_for_update())).scalar_one_or_none()
        if ticket is None:
            raise ToolDenied(f"ticket {ticket_id} not found")
        if ticket.status in ("closed",):
            raise ToolDenied("closed tickets cannot be escalated")
        ticket.status, ticket.escalation_team = "escalated", team
        await audit.record(s, ticket_id, "tool_executed", "tool:escalate_ticket", {"team": team, "reason": reason[:500]})
        return {"ok": True, "ticket_id": ticket_id, "status": "escalated", "team": team}


# NEXUS device tools register themselves on the same server (imported last: they import ToolDenied and mcp from here)
from . import device_tools  # noqa: E402,F401
