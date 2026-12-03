"""Workforce simulation engine.

A *simulated* technician (employees.is_simulated) follows a predefined playbook. Every step is a persisted task-state
transition with a structured event; device changes go through the MCP server (apply_simulated_engineer_fix), and the incident
closes only after verify_device_checks passes. Nothing here acts for a real person: in automatic mode only simulated engineers
are driven; in interactive mode the user, acting as the engineer, advances each step.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Ticket
from ..db.nexus_models import ChatMessage, Conversation, DiagnosticReport, Employee, EngineerAssignment, Incident, Organization, TechnicianTask
from ..db.session import session_scope
from ..services import audit, events
from ..services import incidents as incident_svc
from ..shared.errors import Conflict, Forbidden, NotFound
from ..shared.logging import get_logger
from ..tools.device_tools import DeviceToolError
from . import playbooks

log = get_logger("simulator")


async def create_tasks(s: AsyncSession, inc: Incident, a: EngineerAssignment) -> list[TechnicianTask]:
    issues = [i for i in ((inc.root_cause or {}).get("issues") or []) if i.get("status") != "resolved"]
    title, steps = playbooks.steps_for(issues)
    eng = await s.get(Employee, a.employee_id)
    tasks = []
    for n, st in enumerate(steps, 1):
        t = TechnicianTask(
            incident_id=inc.id,
            assignment_id=a.id,
            employee_id=a.employee_id,
            playbook=title,
            task_name=st["task_name"],
            task_state=st["task_state"],
            sequence=n,
            status="active" if n == 1 else "pending",
            result={"step": {k: v for k, v in st.items() if k != "task_name"}},
            is_simulated=bool(eng and eng.is_simulated),
        )
        s.add(t)
        tasks.append(t)
    await s.flush()
    await events.emit(
        s,
        inc.organization_id,
        "technician.task.updated",
        {
            "assignment_id": str(a.id),
            "playbook": title,
            "state": "ticket_assigned",
            "tasks": len(tasks),
            "simulated": tasks[0].is_simulated if tasks else True,
        },
        incident_id=inc.id,
        conversation_id=inc.conversation_id,
    )
    return tasks


async def _notify_employee(s: AsyncSession, inc: Incident, text: str, meta: dict[str, Any]) -> None:
    if inc.conversation_id:
        s.add(ChatMessage(conversation_id=inc.conversation_id, sender="assistant", content=text, meta=meta))
        conv = await s.get(Conversation, inc.conversation_id)
        if conv:
            conv.status = "resolved" if meta.get("resolved") else conv.status
        await events.emit(
            s, inc.organization_id, "conversation.message.sent", {"text": text[:300], **meta}, incident_id=inc.id, conversation_id=inc.conversation_id
        )


async def advance(task_id: uuid.UUID, tools: Any, *, actor_id: uuid.UUID | None, actor_role: str | None, mode: str) -> dict[str, Any]:
    """Run the active step of the playbook that `task_id` belongs to (any task id of the playbook works)."""
    async with session_scope() as s:
        any_task = await s.get(TechnicianTask, task_id)
        if any_task is None:
            raise NotFound("Technician task", task_id)
        a = await s.get(EngineerAssignment, any_task.assignment_id)
        inc = await s.get(Incident, any_task.incident_id)
        assert a is not None and inc is not None
        if actor_id is not None and actor_id != a.employee_id and actor_role != "it_manager":
            raise Forbidden("Only the assigned engineer can work this task")
        if actor_id is None and not any_task.is_simulated:
            raise Forbidden("The simulator only drives simulated engineers")
        if a.status != "accepted":
            raise Conflict(f"Assignment is {a.status}; accept it first")
        task = (
            (
                await s.execute(
                    select(TechnicianTask)
                    .where(TechnicianTask.assignment_id == a.id, TechnicianTask.status == "active")
                    .order_by(TechnicianTask.sequence)
                    .with_for_update()
                )
            )
            .scalars()
            .first()
        )
        if task is None:
            raise Conflict("This playbook has no active step (it is finished or blocked)")
        step = dict((task.result or {}).get("step") or {})
        ctx = {
            "task_id": str(task.id),
            "seq": task.sequence,
            "org": str(inc.organization_id),
            "device": str(inc.device_id) if inc.device_id else None,
            "incident": str(inc.id),
            "org_uuid": inc.organization_id,
        }
        if step.get("kind") == "review":
            reports = (await s.execute(select(DiagnosticReport).where(DiagnosticReport.incident_id == inc.id))).scalars().all()
            out: dict[str, Any] = {"reviewed_reports": len(reports), "findings": sum(len(r.findings or []) for r in reports)}
        elif step.get("kind") == "investigate":
            out = {"open_issues": [i["issue_code"] for i in (inc.root_cause or {}).get("issues", []) if i.get("status") != "resolved"]}
        elif step.get("kind") == "change_log":
            out = {"change_logged": True, "note": "Change recorded for change control (simulated; no real approver involved)"}
        else:
            out = {}
    # device work goes through MCP outside the transaction above (MCP commits on its own)
    ok = True
    if step.get("kind") == "repair":
        if not ctx["device"]:
            out, ok = {"error": "incident has no device"}, False
        else:
            try:
                out = await tools.call(
                    "apply_simulated_engineer_fix",
                    {"organization_id": ctx["org"], "device_id": ctx["device"], "task_id": ctx["task_id"], "fix_id": step["fix_id"]},
                )
            except DeviceToolError as e:
                out, ok = {"error": e.message}, False
    elif step.get("kind") == "verify":
        try:
            out = await tools.call(
                "verify_device_checks",
                {"organization_id": ctx["org"], "device_id": ctx["device"], "incident_id": ctx["incident"], "checks": step.get("checks") or []},
            )
            ok = bool(out.get("success"))
        except DeviceToolError as e:
            out, ok = {"error": e.message}, False
    async with session_scope() as s:
        task = await s.get(TechnicianTask, uuid.UUID(str(ctx["task_id"])), with_for_update=True)
        inc = await s.get(Incident, uuid.UUID(str(ctx["incident"])))
        a = await s.get(EngineerAssignment, task.assignment_id) if task else None
        assert task is not None and inc is not None and a is not None
        result = {k: v for k, v in out.items() if k not in ("before", "after")}
        task.result = {**(task.result or {}), "outcome": result, "mode": mode, "at": datetime.now(UTC).isoformat()}
        task.status = "done" if ok else "failed"
        actor = "simulator" if actor_id is None else f"engineer:{actor_id}"
        if ok and step.get("kind") == "close":
            await _close(s, inc, a)
        elif ok:
            nxt = (
                await s.execute(select(TechnicianTask).where(TechnicianTask.assignment_id == a.id, TechnicianTask.sequence == task.sequence + 1))
            ).scalar_one_or_none()
            if nxt:
                nxt.status = "active"
        else:
            blocked = TechnicianTask(
                incident_id=inc.id,
                assignment_id=a.id,
                employee_id=a.employee_id,
                playbook=task.playbook,
                task_name=f"Blocked: {task.task_name}",
                task_state="blocked",
                sequence=task.sequence + 100,
                status="done",
                result={"reason": result.get("error") or "verification failed"},
                is_simulated=task.is_simulated,
            )
            s.add(blocked)
            await incident_svc.set_status(s, inc, "in_progress", actor=actor, note=f"Playbook blocked at '{task.task_name}'")
        await events.emit(
            s,
            inc.organization_id,
            "technician.task.updated",
            {
                "task_id": str(task.id),
                "sequence": task.sequence,
                "task": task.task_name,
                "state": task.task_state,
                "status": task.status,
                "outcome": result,
                "simulated": task.is_simulated,
                "mode": mode,
            },
            incident_id=inc.id,
            conversation_id=inc.conversation_id,
        )
        return {"task_id": str(task.id), "state": task.task_state, "status": task.status, "outcome": result}


async def _close(s: AsyncSession, inc: Incident, a: EngineerAssignment) -> None:
    """Only reached after the verify step passed (the close step comes after it in every playbook)."""
    a.status = "completed"
    rc = dict(inc.root_cause or {})
    rc["issues"] = [{**i, "status": "resolved", "resolved_by": "engineer"} if i.get("status") != "resolved" else i for i in rc.get("issues", [])]
    inc.root_cause = rc
    await incident_svc.set_status(
        s, inc, "resolved", actor="technician", note="Engineer playbook completed and verified", resolution=inc.resolution or "engineer"
    )
    eng = await s.get(Employee, a.employee_id)
    if inc.ticket_id:
        await audit.record(s, inc.ticket_id, "resolved_by_engineer", f"engineer:{eng.name if eng else a.employee_id}", {"assignment_id": str(a.id)})
    await events.emit(
        s,
        inc.organization_id,
        "incident.resolved",
        {"by": eng.name if eng else None, "verified": True, "simulated": bool(eng and eng.is_simulated)},
        incident_id=inc.id,
        conversation_id=inc.conversation_id,
    )
    who = f"{eng.name} (simulated engineer)" if eng and eng.is_simulated else (eng.name if eng else "An engineer")
    await _notify_employee(
        s,
        inc,
        f"Good news: {who} finished the repair and the checks on your device now pass. "
        "Your incident is resolved. Reply here if anything still isn't working.",
        {"kind": "resolution", "resolved": True},
    )


# ---------------------------------------------------------------- automatic mode (background tick)
async def tick(tools: Any) -> int:
    """Automatic simulation: simulated engineers accept their new assignments and advance one step per tick."""
    from ..workforce import assignment as asg_svc

    moved = 0
    async with session_scope() as s:
        auto_orgs = {
            o.id for o in (await s.execute(select(Organization))).scalars() if (o.settings or {}).get("simulation_mode", "automatic") == "automatic"
        }
        pending = (
            (
                await s.execute(
                    select(EngineerAssignment)
                    .join(Employee, Employee.id == EngineerAssignment.employee_id)
                    .join(Incident, Incident.id == EngineerAssignment.incident_id)
                    .where(
                        EngineerAssignment.status == "assigned",
                        Employee.is_simulated.is_(True),
                        Incident.organization_id.in_(auto_orgs or {uuid.UUID(int=0)}),
                    )
                )
            )
            .scalars()
            .all()
        )
        for a in pending:
            await asg_svc.accept(s, a, actor_id=None, actor_role=None, actor="simulator", note="auto-accepted (simulated engineer)")
            moved += 1
        active = (
            (
                await s.execute(
                    select(TechnicianTask.id)
                    .join(Incident, Incident.id == TechnicianTask.incident_id)
                    .where(
                        TechnicianTask.status == "active",
                        TechnicianTask.is_simulated.is_(True),
                        Incident.organization_id.in_(auto_orgs or {uuid.UUID(int=0)}),
                    )
                )
            )
            .scalars()
            .all()
        )
    for tid in active:
        try:
            await advance(tid, tools, actor_id=None, actor_role=None, mode="automatic")
            moved += 1
        except (Conflict, Forbidden) as e:
            log.info("simulator_skip", task_id=str(tid), reason=e.message)
    return moved


async def ticket_assignee(s: AsyncSession, inc: Incident) -> str | None:
    t = await s.get(Ticket, inc.ticket_id) if inc.ticket_id else None
    return t.assignee if t else None
