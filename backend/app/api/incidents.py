from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import TicketEvent
from ..db.nexus_models import (
    Device,
    DeviceDiagnostic,
    DeviceVerification,
    DiagnosticReport,
    Employee,
    EngineerAssignment,
    Incident,
    NexusEvent,
    RemediationExecution,
    RemediationPlan,
    TechnicianTask,
)
from ..db.session import get_session, session_scope
from ..schemas.nexus import (
    AssignIn,
    AssignmentOut,
    DiagnosticOut,
    EscalateIn,
    IncidentCreate,
    IncidentOut,
    PlanOut,
    ReportOut,
    TaskOut,
    VerificationOut,
)
from ..services import events
from ..services import incidents as incident_svc
from ..shared.api import Page, PageParams, page_params, poll_stream
from ..shared.errors import Conflict, Forbidden, NotFound
from ..workforce import assignment as assignment_svc
from .deps import write_guard
from .identity import Actor, authorized_device, current_actor, parse_uuid, require_role, stream_actor

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])


async def load_incident(s: AsyncSession, actor: Actor, incident_id: str, *, for_update: bool = False) -> Incident:
    inc = await s.get(Incident, parse_uuid(incident_id, "incident_id"), with_for_update=for_update)
    if inc is None or inc.organization_id != actor.organization_id:
        raise NotFound("Incident", incident_id)
    if not actor.is_staff and inc.employee_id != actor.employee_id:
        raise NotFound("Incident", incident_id)
    return inc


async def incident_out(s: AsyncSession, inc: Incident) -> IncidentOut:
    o = IncidentOut.model_validate(inc)
    if inc.employee_id:
        e = await s.get(Employee, inc.employee_id)
        o.employee_name = e.name if e else None
    if inc.device_id:
        d = await s.get(Device, inc.device_id)
        o.device_hostname = d.hostname if d else None
    a = (
        await s.execute(
            select(EngineerAssignment, Employee.name)
            .join(Employee, Employee.id == EngineerAssignment.employee_id)
            .where(EngineerAssignment.incident_id == inc.id, EngineerAssignment.status.in_(("assigned", "accepted", "completed")))
            .order_by(EngineerAssignment.assigned_at.desc())
        )
    ).first()
    o.assigned_engineer = a[1] if a else None
    return o


@router.get("", response_model=Page[IncidentOut])
async def list_incidents(
    page: PageParams = Depends(page_params),
    actor: Actor = Depends(current_actor),
    s: AsyncSession = Depends(get_session, scope="function"),
    status: str | None = None,
    severity: str | None = None,
    category: str | None = None,
    q: str | None = Query(None, max_length=100),
    device_id: str | None = None,
):
    stmt = select(Incident).where(Incident.organization_id == actor.organization_id)
    if not actor.is_staff:
        stmt = stmt.where(Incident.employee_id == actor.employee_id)
    if status:
        stmt = stmt.where(Incident.status.in_(status.split(",")))
    if severity:
        stmt = stmt.where(Incident.severity.in_(severity.split(",")))
    if category:
        stmt = stmt.where(Incident.category.in_(category.split(",")))
    if device_id:
        stmt = stmt.where(Incident.device_id == parse_uuid(device_id, "device_id"))
    if q:
        like = f"%{q.replace('%', '')}%"
        stmt = stmt.where(or_(Incident.title.ilike(like), Incident.description.ilike(like)))
    total = (await s.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await s.execute(stmt.order_by(Incident.created_at.desc()).limit(page.limit).offset(page.offset))).scalars()
    return Page[IncidentOut](items=[await incident_out(s, i) for i in rows], total=total, limit=page.limit, offset=page.offset)


@router.post("", response_model=IncidentOut, status_code=201, dependencies=[write_guard()])
async def create_incident(body: IncidentCreate, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    if body.device_id:
        await authorized_device(s, actor, body.device_id)
    emp = await s.get(Employee, actor.employee_id)
    inc = await incident_svc.create_incident(
        s,
        organization_id=actor.organization_id,
        employee=emp,
        title=body.title,
        description=body.description,
        device_id=body.device_id,
        severity=body.severity,
        actor=actor.label,
        channel="web",
    )
    return await incident_out(s, inc)


@router.get("/{incident_id}", response_model=IncidentOut)
async def get_incident(incident_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    return await incident_out(s, await load_incident(s, actor, incident_id))


@router.get("/{incident_id}/timeline")
async def timeline(incident_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    """Domain events and the ticket's audit trail, merged in time order."""
    inc = await load_incident(s, actor, incident_id)
    evs = [
        events.to_contract(e)
        for e in (await s.execute(select(NexusEvent).where(NexusEvent.incident_id == inc.id).order_by(NexusEvent.seq).limit(1000))).scalars()
    ]
    audit = []
    if inc.ticket_id:
        audit = [
            {
                "kind": "audit",
                "event_type": f"audit.{r.kind}",
                "actor": r.actor,
                "data": r.data,
                "timestamp": r.created_at.isoformat(),
                "run_id": r.run_id,
            }
            for r in (await s.execute(select(TicketEvent).where(TicketEvent.ticket_id == inc.ticket_id).order_by(TicketEvent.id))).scalars()
        ]
    for e in evs:
        e["kind"] = "event"
    return sorted([*evs, *audit], key=lambda x: x["timestamp"] or "")


@router.get("/{incident_id}/diagnostics")
async def incident_diagnostics(incident_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    inc = await load_incident(s, actor, incident_id)
    reports = (
        await s.execute(select(DiagnosticReport).where(DiagnosticReport.incident_id == inc.id).order_by(DiagnosticReport.created_at))
    ).scalars()
    raw = (await s.execute(select(DeviceDiagnostic).where(DeviceDiagnostic.incident_id == inc.id).order_by(DeviceDiagnostic.created_at))).scalars()
    return {
        "reports": [ReportOut.model_validate(r) for r in reports],
        "raw": [DiagnosticOut.model_validate(d) for d in raw],
        "root_cause": inc.root_cause,
    }


async def plans_out(s: AsyncSession, plans: list[RemediationPlan]) -> list[PlanOut]:
    if not plans:
        return []
    ids = [p.id for p in plans]
    execs: dict = {}
    for ex in (
        await s.execute(select(RemediationExecution).where(RemediationExecution.plan_id.in_(ids)).order_by(RemediationExecution.created_at))
    ).scalars():
        execs.setdefault(ex.plan_id, []).append(
            {
                "id": str(ex.id),
                "status": ex.status,
                "execution_mode": ex.execution_mode,
                "result": ex.result,
                "before_state": ex.before_state,
                "after_state": ex.after_state,
                "created_at": ex.created_at.isoformat(),
            }
        )
    ver: dict = {}
    for v in (
        await s.execute(select(DeviceVerification).where(DeviceVerification.plan_id.in_(ids)).order_by(DeviceVerification.verified_at))
    ).scalars():
        ver[v.plan_id] = VerificationOut.model_validate(v).model_dump(mode="json")
    out = []
    for p in plans:
        o = PlanOut.model_validate(p)
        o.executions, o.verification = execs.get(p.id, []), ver.get(p.id)
        inc = await s.get(Incident, p.incident_id)
        dev = await s.get(Device, p.device_id)
        o.incident_title, o.device_hostname = (inc.title if inc else None), (dev.hostname if dev else None)
        out.append(o)
    return out


@router.get("/{incident_id}/remediations", response_model=list[PlanOut])
async def incident_remediations(incident_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    inc = await load_incident(s, actor, incident_id)
    plans = list(
        (await s.execute(select(RemediationPlan).where(RemediationPlan.incident_id == inc.id).order_by(RemediationPlan.created_at))).scalars()
    )
    return await plans_out(s, plans)


@router.get("/{incident_id}/verifications", response_model=list[VerificationOut])
async def incident_verifications(incident_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    inc = await load_incident(s, actor, incident_id)
    rows = (
        await s.execute(select(DeviceVerification).where(DeviceVerification.incident_id == inc.id).order_by(DeviceVerification.verified_at))
    ).scalars()
    return [VerificationOut.model_validate(v) for v in rows]


@router.post("/{incident_id}/escalate", response_model=IncidentOut, dependencies=[write_guard()])
async def escalate(
    incident_id: str,
    body: EscalateIn,
    request: Request,
    actor: Actor = Depends(current_actor),
    s: AsyncSession = Depends(get_session, scope="function"),
):
    inc = await load_incident(s, actor, incident_id, for_update=True)
    if inc.status in ("resolved", "closed"):
        raise Conflict(f"Incident is {inc.status}")
    if inc.status in ("assigned", "in_progress"):
        raise Conflict("Incident is already with an engineer")
    cfg = request.app.state.settings
    skills = body.required_skills or inc.required_skills or ["desktop_support"]
    await incident_svc.set_status(s, inc, "escalated", actor=actor.label, note=body.reason, required_skills=skills)
    await events.emit(
        s,
        inc.organization_id,
        "incident.escalated",
        {"reason": body.reason, "required_skills": skills, "by": actor.label},
        incident_id=inc.id,
        conversation_id=inc.conversation_id,
    )
    await assignment_svc.assign(
        s, inc, cfg.match_weights, accept_sla_minutes=cfg.accept_sla_minutes, actor=actor.label, why=f"manual escalation: {body.reason}"
    )
    return await incident_out(s, inc)


@router.post("/{incident_id}/assign", response_model=AssignmentOut | None, dependencies=[write_guard()])
async def assign(
    incident_id: str,
    body: AssignIn,
    request: Request,
    actor: Actor = Depends(require_role("it_manager")),
    s: AsyncSession = Depends(get_session, scope="function"),
):
    inc = await load_incident(s, actor, incident_id, for_update=True)
    if inc.status in ("resolved", "closed"):
        raise Conflict(f"Incident is {inc.status}")
    if not inc.required_skills:
        inc.required_skills = ["desktop_support"]
    cfg = request.app.state.settings
    a = await assignment_svc.assign(
        s, inc, cfg.match_weights, accept_sla_minutes=cfg.accept_sla_minutes, engineer_id=body.engineer_id, actor=actor.label, why="manual assignment"
    )
    if a is None:
        return None
    from .workforce import assignment_out

    return await assignment_out(s, a)


@router.get("/{incident_id}/assignments", response_model=list[AssignmentOut])
async def incident_assignments(incident_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    inc = await load_incident(s, actor, incident_id)
    from .workforce import assignment_out

    rows = (
        await s.execute(select(EngineerAssignment).where(EngineerAssignment.incident_id == inc.id).order_by(EngineerAssignment.assigned_at))
    ).scalars()
    return [await assignment_out(s, a) for a in rows]


@router.get("/{incident_id}/tasks", response_model=list[TaskOut])
async def incident_tasks(incident_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    inc = await load_incident(s, actor, incident_id)
    rows = (
        await s.execute(
            select(TechnicianTask).where(TechnicianTask.incident_id == inc.id).order_by(TechnicianTask.created_at, TechnicianTask.sequence)
        )
    ).scalars()
    return [TaskOut.model_validate(t) for t in rows]


@router.get(
    "/{incident_id}/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Live events for this incident"}},
)
async def incident_events(
    incident_id: str, actor: Actor = Depends(stream_actor), after: int = Query(0, ge=0), last_event_id: str | None = Header(default=None)
):
    async with session_scope() as s:
        inc = await load_incident(s, actor, incident_id)
        iid, org = inc.id, inc.organization_id
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def fetch(a: int):
        async with session_scope() as s:
            return await events.events_after(s, org, a, incident_id=iid)

    async def done() -> bool:
        async with session_scope() as s:
            i = await s.get(Incident, iid)
            return i is None or i.status in ("resolved", "closed")

    if actor.role == "employee":
        raise Forbidden("Employees follow progress in their conversation")  # staff view of the full incident stream
    return StreamingResponse(
        poll_stream(fetch, done, start_after=start, max_seconds=600),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
