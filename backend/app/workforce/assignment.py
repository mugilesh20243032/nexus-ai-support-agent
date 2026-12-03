"""Assignment lifecycle: INCIDENT_CREATED -> REQUIREMENTS_EXTRACTED -> ELIGIBLE_ENGINEERS_FILTERED -> CANDIDATES_RANKED ->
ENGINEER_ASSIGNED -> ENGINEER_ACCEPTED -> WORK_IN_PROGRESS -> RESOLUTION_REVIEW -> VERIFIED_AND_CLOSED.

A rejection or a missed acceptance deadline re-runs matching without the engineers who already declined, and records why.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Ticket
from ..db.nexus_models import Employee, EngineerAssignment, Incident, Organization
from ..services import audit, events
from ..services import incidents as incident_svc
from ..shared.errors import Conflict, Forbidden
from . import matching


async def _org_settings(s: AsyncSession, org_id: uuid.UUID) -> dict[str, Any]:
    org = await s.get(Organization, org_id)
    return dict(org.settings or {}) if org else {}


async def assign(
    s: AsyncSession,
    inc: Incident,
    weights: dict[str, float],
    *,
    accept_sla_minutes: int,
    engineer_id: uuid.UUID | None = None,
    actor: str = "assignment_engine",
    why: str = "escalated",
) -> EngineerAssignment | None:
    previous = list((await s.execute(select(EngineerAssignment).where(EngineerAssignment.incident_id == inc.id))).scalars())
    if any(a.status in matching.ACTIVE for a in previous):
        raise Conflict("This incident already has an active assignment")
    excluded = {a.employee_id for a in previous if a.status in ("rejected", "expired")}
    required = list(inc.required_skills or [])
    ranked = await matching.rank(s, inc.organization_id, required, weights, excluded=excluded)
    await events.emit(
        s,
        inc.organization_id,
        "agent.progress",
        {
            "agent": "assignment",
            "step": "candidates_ranked",
            "required_skills": required,
            "eligible": sum(c.eligible for c in ranked),
            "considered": len(ranked),
        },
        incident_id=inc.id,
        conversation_id=inc.conversation_id,
        run_id=inc.run_id,
    )
    if engineer_id:
        chosen = next((c for c in ranked if c.engineer_id == engineer_id), None)
        if chosen is None:
            raise Conflict("That engineer is not in this organization")
        if not chosen.eligible:
            raise Conflict(f"{chosen.name} is not eligible: {'; '.join(chosen.reasons)}")  # a manual pick can't bypass eligibility
    else:
        chosen = next((c for c in ranked if c.eligible), None)
    if chosen is None:
        await incident_svc.set_status(s, inc, "escalated", actor=actor, note="No eligible engineer available; waiting for capacity")
        return None
    settings = await _org_settings(s, inc.organization_id)
    sla = int(settings.get("accept_sla_minutes", accept_sla_minutes))
    reason = matching.explain(chosen, required, [c for c in ranked if c is not chosen])
    if engineer_id:
        reason = f"Assigned manually by {actor}. " + reason
    a = EngineerAssignment(
        incident_id=inc.id,
        employee_id=chosen.engineer_id,
        matching_score=chosen.score,
        breakdown={
            "factors": chosen.factors,
            "required_skills": required,
            "weights": weights,
            "trigger": why,
            "candidates": [c.as_dict() for c in ranked[:8]],
        },
        reason=reason,
        attempt=len(previous) + 1,
        accept_deadline=datetime.now(UTC) + timedelta(minutes=sla),
    )
    s.add(a)
    await s.flush()
    await incident_svc.set_status(s, inc, "assigned", actor=actor, note=f"Assigned to {chosen.name}")
    if inc.ticket_id:
        t = await s.get(Ticket, inc.ticket_id)
        if t:
            t.assignee = chosen.name[:80]
        await audit.record(s, inc.ticket_id, "engineer_assigned", actor, {"engineer": chosen.name, "score": chosen.score, "attempt": a.attempt})
    await events.emit(
        s,
        inc.organization_id,
        "engineer.assigned",
        {
            "assignment_id": str(a.id),
            "engineer_id": str(chosen.engineer_id),
            "engineer": chosen.name,
            "score": chosen.score,
            "factors": chosen.factors,
            "reason": reason,
            "attempt": a.attempt,
        },
        incident_id=inc.id,
        conversation_id=inc.conversation_id,
        run_id=inc.run_id,
    )
    return a


def _can_respond(a: EngineerAssignment, actor_id: uuid.UUID | None, actor_role: str | None) -> None:
    if actor_id is None:  # the workforce simulator, acting for a simulated engineer
        return
    if actor_id != a.employee_id and actor_role != "it_manager":
        raise Forbidden("Only the assigned engineer (or an IT manager) can respond to this assignment")


async def accept(
    s: AsyncSession, a: EngineerAssignment, *, actor_id: uuid.UUID | None, actor_role: str | None, actor: str, note: str | None = None
) -> Incident:
    _can_respond(a, actor_id, actor_role)
    if a.status != "assigned":
        raise Conflict(f"Assignment is {a.status}")
    a.status, a.responded_at, a.response_note = "accepted", datetime.now(UTC), note
    inc = await s.get(Incident, a.incident_id)
    assert inc is not None
    await incident_svc.set_status(s, inc, "in_progress", actor=actor, note="Engineer accepted")
    eng = await s.get(Employee, a.employee_id)
    await events.emit(
        s,
        inc.organization_id,
        "assignment.accepted",
        {"assignment_id": str(a.id), "engineer": eng.name if eng else None, "by": actor},
        incident_id=inc.id,
        conversation_id=inc.conversation_id,
    )
    from ..simulator import engine  # creates the playbook tasks

    await engine.create_tasks(s, inc, a)
    return inc


async def decline(
    s: AsyncSession,
    a: EngineerAssignment,
    status: str,
    *,
    weights: dict[str, float],
    accept_sla_minutes: int,
    actor_id: uuid.UUID | None,
    actor_role: str | None,
    actor: str,
    note: str | None,
) -> EngineerAssignment | None:
    """Reject (by the engineer) or expire (missed SLA): record why, then re-run matching without them."""
    if status == "rejected":
        _can_respond(a, actor_id, actor_role)
    if a.status != "assigned":
        raise Conflict(f"Assignment is {a.status}")
    a.status, a.responded_at, a.response_note = status, datetime.now(UTC), note
    inc = await s.get(Incident, a.incident_id)
    assert inc is not None
    eng = await s.get(Employee, a.employee_id)
    await events.emit(
        s,
        inc.organization_id,
        f"assignment.{status}",
        {"assignment_id": str(a.id), "engineer": eng.name if eng else None, "reason": note, "by": actor},
        incident_id=inc.id,
        conversation_id=inc.conversation_id,
    )
    inc.status = "escalated"
    return await assign(
        s, inc, weights, accept_sla_minutes=accept_sla_minutes, actor=actor, why=f"reassignment after {status}: {note or 'no reason given'}"
    )


async def expire_overdue(s: AsyncSession, weights: dict[str, float], accept_sla_minutes: int, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    rows = list(
        (
            await s.execute(
                select(EngineerAssignment)
                .where(EngineerAssignment.status == "assigned", EngineerAssignment.accept_deadline < now)
                .with_for_update(skip_locked=True)
            )
        ).scalars()
    )
    for a in rows:
        await decline(
            s,
            a,
            "expired",
            weights=weights,
            accept_sla_minutes=accept_sla_minutes,
            actor_id=None,
            actor_role=None,
            actor="sla_monitor",
            note="not accepted within the acceptance SLA",
        )
    return len(rows)
