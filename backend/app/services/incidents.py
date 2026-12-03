"""Incidents reuse the original ticket system: every incident owns a ticket, so the existing inbox, audit trail, runs and
approvals keep working and show NEXUS work too."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Ticket
from ..db.nexus_models import Employee, Incident
from . import audit, events

SLA_HOURS = {"sev1": 4, "sev2": 8, "sev3": 24, "sev4": 72}
# incident status -> ticket status (the ticket lifecycle is coarser)
TICKET_STATUS = {
    "open": "open",
    "diagnosing": "in_progress",
    "awaiting_approval": "waiting_approval",
    "remediating": "in_progress",
    "escalated": "escalated",
    "assigned": "escalated",
    "in_progress": "escalated",
    "resolved": "resolved",
    "closed": "closed",
    "failed": "open",
}


async def create_incident(
    s: AsyncSession,
    *,
    organization_id: uuid.UUID,
    employee: Employee | None,
    title: str,
    description: str,
    device_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    severity: str | None = None,
    actor: str = "agent",
    channel: str = "chat",
) -> Incident:
    t = Ticket(
        subject=title[:200],
        body=description[:8000] if len(description) >= 10 else f"{description} (reported via NEXUS)",
        customer_email=employee.email if employee else "it-ops@nexus.example",
        channel=channel,
        status="in_progress",
    )
    s.add(t)
    await s.flush()
    inc = Incident(
        organization_id=organization_id,
        ticket_id=t.id,
        employee_id=employee.id if employee else None,
        device_id=device_id,
        conversation_id=conversation_id,
        title=title[:200],
        description=description,
        severity=severity,
        status="open",
        sla_due_at=datetime.now(UTC) + timedelta(hours=SLA_HOURS.get(severity or "sev3", 24)),
    )
    s.add(inc)
    await s.flush()
    await audit.record(s, t.id, "created", actor, {"incident_id": str(inc.id), "source": "nexus"})
    await events.emit(
        s,
        organization_id,
        "incident.created",
        {"title": inc.title, "severity": severity, "ticket_id": t.id},
        incident_id=inc.id,
        conversation_id=conversation_id,
    )
    return inc


async def set_status(
    s: AsyncSession, inc: Incident, status: str, *, actor: str = "agent", note: str | None = None, run_id: str | None = None, **extra: Any
) -> None:
    if inc.status == status and not extra:
        return
    old, inc.status = inc.status, status
    for k, v in extra.items():
        setattr(inc, k, v)
    if status in ("resolved", "closed") and inc.resolved_at is None:
        inc.resolved_at = datetime.now(UTC)
    if inc.ticket_id:
        t = await s.get(Ticket, inc.ticket_id)
        if t:
            t.status = TICKET_STATUS.get(status, t.status)
            if inc.category:
                t.category = None if inc.category not in ("security", "outage") else inc.category  # ticket categories are support labels
        await audit.record(s, inc.ticket_id, "incident_status", actor, {"from": old, "to": status, "note": note}, run_id=run_id)
    await events.emit(
        s,
        inc.organization_id,
        "incident.updated",
        {"from": old, "to": status, "note": note},
        incident_id=inc.id,
        conversation_id=inc.conversation_id,
        run_id=run_id,
    )
