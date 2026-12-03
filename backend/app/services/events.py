"""NEXUS domain events: persisted first, then streamed (SSE) from the table, so the UI only ever shows what really happened."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.nexus_models import NexusEvent
from ..shared.logging import get_logger

log = get_logger("events")

EVENT_TYPES = {
    "conversation.message.received",
    "conversation.message.sent",
    "incident.created",
    "incident.updated",
    "agent.started",
    "agent.progress",
    "agent.completed",
    "agent.failed",
    "diagnostic.completed",
    "remediation.proposed",
    "remediation.blocked",
    "approval.required",
    "approval.granted",
    "approval.rejected",
    "approval.expired",
    "remediation.executed",
    "remediation.failed",
    "verification.completed",
    "incident.escalated",
    "engineer.assigned",
    "assignment.accepted",
    "assignment.rejected",
    "assignment.expired",
    "technician.task.updated",
    "incident.resolved",
    "workflow.failed",
    "workflow.retried",
    "workflow.completed",
    "device.registered",
    "device.health",
}


async def emit(
    s: AsyncSession,
    organization_id: uuid.UUID,
    event_type: str,
    data: dict[str, Any] | None = None,
    *,
    incident_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    run_id: str | None = None,
    correlation_id: str | None = None,
) -> NexusEvent:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event type {event_type}")
    ev = NexusEvent(
        organization_id=organization_id,
        event_type=event_type,
        payload=data or {},
        incident_id=incident_id,
        conversation_id=conversation_id,
        run_id=run_id,
        correlation_id=correlation_id or run_id,
    )
    s.add(ev)
    return ev


def to_contract(e: NexusEvent) -> dict[str, Any]:
    """The published SSE/REST event contract. `seq` is the resume cursor (also sent as the SSE id)."""
    # no "type" key: SSE frames go out as the default "message" event so one EventSource handler receives every type
    return {
        "seq": e.seq,
        "event_id": str(e.event_id),
        "event_type": e.event_type,
        "run_id": e.run_id,
        "incident_id": str(e.incident_id) if e.incident_id else None,
        "conversation_id": str(e.conversation_id) if e.conversation_id else None,
        "timestamp": e.created_at.isoformat() if e.created_at else None,
        "data": e.payload,
    }


async def events_after(
    s: AsyncSession,
    organization_id: uuid.UUID,
    after: int,
    *,
    incident_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    q = select(NexusEvent).where(NexusEvent.organization_id == organization_id, NexusEvent.seq > after)
    if incident_id:
        q = q.where(NexusEvent.incident_id == incident_id)
    if conversation_id:
        q = q.where(NexusEvent.conversation_id == conversation_id)
    rows = (await s.execute(q.order_by(NexusEvent.seq).limit(limit))).scalars().all()
    return [to_contract(r) for r in rows]
