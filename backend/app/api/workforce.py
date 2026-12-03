from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.nexus_models import Employee, EngineerAssignment, Incident, TechnicianTask
from ..db.session import get_session, session_scope
from ..schemas.nexus import AssignmentOut, RespondIn, TaskOut
from ..shared.errors import Conflict, NotFound
from ..simulator import engine
from ..workforce import assignment as assignment_svc
from .deps import write_guard
from .identity import Actor, parse_uuid, require_role

router = APIRouter(prefix="/api/v1", tags=["workforce"])
staff = require_role("engineer", "it_manager")


async def assignment_out(s: AsyncSession, a: EngineerAssignment) -> AssignmentOut:
    o = AssignmentOut.model_validate(a)
    e = await s.get(Employee, a.employee_id)
    i = await s.get(Incident, a.incident_id)
    o.engineer_name, o.incident_title = (e.name if e else None), (i.title if i else None)
    return o


async def _assignment(s: AsyncSession, actor: Actor, assignment_id: str, for_update: bool = False) -> EngineerAssignment:
    a = await s.get(EngineerAssignment, parse_uuid(assignment_id, "assignment_id"), with_for_update=for_update)
    inc = await s.get(Incident, a.incident_id) if a else None
    if a is None or inc is None or inc.organization_id != actor.organization_id:
        raise NotFound("Assignment", assignment_id)
    return a


@router.get("/assignments", response_model=list[AssignmentOut])
async def assignments(
    actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function"), status: str | None = None, mine: bool = False
):
    stmt = (
        select(EngineerAssignment)
        .join(Incident, Incident.id == EngineerAssignment.incident_id)
        .where(Incident.organization_id == actor.organization_id)
    )
    if status:
        stmt = stmt.where(EngineerAssignment.status.in_(status.split(",")))
    if mine:
        stmt = stmt.where(EngineerAssignment.employee_id == actor.employee_id)
    rows = (await s.execute(stmt.order_by(EngineerAssignment.assigned_at.desc()).limit(200))).scalars()
    return [await assignment_out(s, a) for a in rows]


@router.post("/assignments/{assignment_id}/accept", response_model=AssignmentOut, dependencies=[write_guard()])
async def accept(assignment_id: str, body: RespondIn, actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function")):
    a = await _assignment(s, actor, assignment_id, for_update=True)
    await assignment_svc.accept(s, a, actor_id=actor.employee_id, actor_role=actor.role, actor=actor.label, note=body.note)
    return await assignment_out(s, a)


@router.post("/assignments/{assignment_id}/reject", response_model=AssignmentOut | None, dependencies=[write_guard()])
async def reject(
    assignment_id: str, body: RespondIn, request: Request, actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function")
):
    """The engineer declines; matching runs again without them. Returns the new assignment (or null when nobody is eligible)."""
    a = await _assignment(s, actor, assignment_id, for_update=True)
    cfg = request.app.state.settings
    new = await assignment_svc.decline(
        s,
        a,
        "rejected",
        weights=cfg.match_weights,
        accept_sla_minutes=cfg.accept_sla_minutes,
        actor_id=actor.employee_id,
        actor_role=actor.role,
        actor=actor.label,
        note=body.note,
    )
    return await assignment_out(s, new) if new else None


@router.get("/technician-tasks", response_model=list[TaskOut])
async def tasks(
    actor: Actor = Depends(staff),
    s: AsyncSession = Depends(get_session, scope="function"),
    mine: bool = False,
    assignment_id: str | None = None,
    status: str | None = None,
):
    stmt = select(TechnicianTask).join(Incident, Incident.id == TechnicianTask.incident_id).where(Incident.organization_id == actor.organization_id)
    if mine:
        stmt = stmt.where(TechnicianTask.employee_id == actor.employee_id)
    if assignment_id:
        stmt = stmt.where(TechnicianTask.assignment_id == parse_uuid(assignment_id, "assignment_id"))
    if status:
        stmt = stmt.where(TechnicianTask.status.in_(status.split(",")))
    rows = (await s.execute(stmt.order_by(TechnicianTask.created_at.desc(), TechnicianTask.sequence).limit(300))).scalars()
    return [TaskOut.model_validate(t) for t in rows]


@router.get("/technician-tasks/{task_id}", response_model=TaskOut)
async def task(task_id: str, actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function")):
    t = await s.get(TechnicianTask, parse_uuid(task_id, "task_id"))
    inc = await s.get(Incident, t.incident_id) if t else None
    if t is None or inc is None or inc.organization_id != actor.organization_id:
        raise NotFound("Technician task", task_id)
    return TaskOut.model_validate(t)


@router.post("/technician-tasks/{task_id}/advance", dependencies=[write_guard()])
async def advance(task_id: str, request: Request, actor: Actor = Depends(staff)):
    """Interactive simulation: you, acting as the assigned engineer, perform the playbook's next step."""
    async with session_scope() as s:
        t = await s.get(TechnicianTask, parse_uuid(task_id, "task_id"))
        inc = await s.get(Incident, t.incident_id) if t else None
        if t is None or inc is None or inc.organization_id != actor.organization_id:
            raise NotFound("Technician task", task_id)
        if not t.is_simulated:
            raise Conflict("This task belongs to a real engineer; the simulator does not perform real work")
    return await engine.advance(t.id, request.app.state.devices, actor_id=actor.employee_id, actor_role=actor.role, mode="interactive")
