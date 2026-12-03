"""Remediation plans and their human decisions. Approving here records the decision durably, then resumes the paused workflow,
which executes through MCP (where the approval is checked again)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AgentRun, Approval
from ..db.nexus_models import Device, DeviceVerification, Incident, RemediationPlan
from ..db.session import get_session, session_scope
from ..schemas.nexus import DecisionIn, PlanOut, VerificationOut
from ..services import audit, events
from ..shared.errors import AppError, Conflict, Forbidden, NotFound
from ..tools.device_tools import DeviceToolError
from .deps import write_guard
from .identity import Actor, current_actor, parse_uuid, require_role
from .incidents import plans_out

router = APIRouter(prefix="/api/v1/remediations", tags=["remediations"])


async def load_plan(s: AsyncSession, actor: Actor, plan_id: str, *, for_update: bool = False) -> tuple[RemediationPlan, Incident, Device]:
    p = await s.get(RemediationPlan, parse_uuid(plan_id, "plan_id"), with_for_update=for_update)
    inc = await s.get(Incident, p.incident_id) if p else None
    if p is None or inc is None or inc.organization_id != actor.organization_id:
        raise NotFound("Remediation plan", plan_id)
    dev = await s.get(Device, p.device_id)
    assert dev is not None
    if not actor.is_staff and dev.owner_id != actor.employee_id:
        raise NotFound("Remediation plan", plan_id)
    return p, inc, dev


@router.get("", response_model=list[PlanOut])
async def list_plans(
    actor: Actor = Depends(current_actor),
    s: AsyncSession = Depends(get_session, scope="function"),
    status: str | None = None,
    risk: str | None = None,
):
    stmt = (
        select(RemediationPlan)
        .join(Incident, Incident.id == RemediationPlan.incident_id)
        .join(Device, Device.id == RemediationPlan.device_id)
        .where(Incident.organization_id == actor.organization_id)
    )
    if not actor.is_staff:
        stmt = stmt.where(Device.owner_id == actor.employee_id)
    if status:
        stmt = stmt.where(RemediationPlan.status.in_(status.split(",")))
    if risk:
        stmt = stmt.where(RemediationPlan.risk_level.in_(risk.split(",")))
    rows = list((await s.execute(stmt.order_by(RemediationPlan.created_at.desc()).limit(200))).scalars())
    return await plans_out(s, rows)


@router.get("/{plan_id}", response_model=PlanOut)
async def get_plan(plan_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    p, _, _ = await load_plan(s, actor, plan_id)
    return (await plans_out(s, [p]))[0]


async def _decide(request: Request, actor: Actor, plan_id: str, decision: str, note: str | None) -> dict:
    async with session_scope() as s:
        p, inc, dev = await load_plan(s, actor, plan_id, for_update=True)
        # who may approve: IT staff, or the employee for their own device (assisted mode); never someone from another org
        if not actor.is_staff and dev.owner_id != actor.employee_id:
            raise Forbidden("You can only decide on actions for your own device")
        if p.approval_id is None:
            raise Conflict("This plan does not need a decision", {"status": p.status})
        a = await s.get(Approval, p.approval_id, with_for_update=True)
        assert a is not None
        if a.status != "pending" or p.status != "awaiting_approval":
            raise Conflict(f"Approval {a.id} is already {a.status}", {"plan_status": p.status})
        run = await s.get(AgentRun, a.run_id, with_for_update=True)
        if run is None or run.status != "waiting_approval":
            raise Conflict(f"Run {a.run_id} is not waiting for this approval")
        expired = a.expires_at is not None and a.expires_at <= datetime.now(UTC)
        verdict = "expired" if expired else decision
        a.status = {"approve": "approved", "reject": "rejected", "expired": "expired"}[verdict]
        a.decided_by, a.decision_note, a.decided_at = actor.label[:80], note, datetime.now(UTC)
        p.status = {"approve": "approved", "reject": "rejected", "expired": "expired"}[verdict]
        await audit.record(
            s,
            a.ticket_id,
            "approval_decided",
            actor.label,
            {"approval_id": a.id, "action": a.action, "decision": verdict, "plan_id": str(p.id), "risk": a.risk_level, "note": note},
            run_id=a.run_id,
        )
        await audit.run_event(s, a.run_id, "approval", "human_approval", a.status, approval_id=a.id, approver=actor.label)
        run_id = a.run_id
    await request.app.state.nexus.resume(run_id, {"decision": verdict, "approver": actor.label, "note": note})
    if expired:
        raise AppError("approval_expired", "The approval window had passed, so the action was not run. The incident goes to an engineer.", 409)
    return {"plan_id": plan_id, "decision": verdict, "run_id": run_id}


@router.post("/{plan_id}/approve", status_code=202, dependencies=[write_guard()])
async def approve(plan_id: str, body: DecisionIn, request: Request, actor: Actor = Depends(current_actor)):
    return await _decide(request, actor, plan_id, "approve", body.note)


@router.post("/{plan_id}/reject", status_code=202, dependencies=[write_guard()])
async def reject(plan_id: str, body: DecisionIn, request: Request, actor: Actor = Depends(current_actor)):
    return await _decide(request, actor, plan_id, "reject", body.note)


@router.post("/{plan_id}/execute", dependencies=[write_guard()])
async def execute(plan_id: str, request: Request, actor: Actor = Depends(require_role("engineer", "it_manager"))):
    """Recovery path: run an already-authorized plan whose workflow stopped before executing it. Idempotent with the workflow's
    own call (same key), and the MCP server re-checks the approval, so this can never run an action twice or without approval."""
    async with session_scope() as s:
        p, inc, dev = await load_plan(s, actor, plan_id)
        if p.status not in ("approved", "failed") or p.approval_id is None:
            raise Conflict(f"Plan is {p.status}; only an approved plan can be executed")
        args = {
            "organization_id": str(inc.organization_id),
            "device_id": str(dev.id),
            "plan_id": str(p.id),
            "approval_id": p.approval_id,
            "idempotency_key": f"{p.id}:{p.approval_id}",
            **(p.params or {}),
        }
        action, iid = p.action_id, str(inc.id)
    tools = request.app.state.devices
    try:
        out = await tools.call(action, args)
        ver = await tools.call(
            "verify_remediation",
            {"organization_id": args["organization_id"], "device_id": args["device_id"], "plan_id": args["plan_id"], "incident_id": iid},
        )
    except DeviceToolError as e:
        raise AppError("tool_denied" if e.denied else "tool_failed", e.message, 403 if e.denied else 502) from None
    async with session_scope() as s:
        await events.emit(
            s,
            actor.organization_id,
            "remediation.executed",
            {"plan_id": plan_id, "by": actor.label, "note": out.get("note"), "replayed": out.get("replayed", False)},
            incident_id=parse_uuid(iid),
        )
        await events.emit(
            s, actor.organization_id, "verification.completed", {"plan_id": plan_id, "success": ver.get("success")}, incident_id=parse_uuid(iid)
        )
    return {"execution": out, "verification": ver}


@router.get("/{plan_id}/verify", response_model=VerificationOut | None)
async def verification(plan_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    p, _, _ = await load_plan(s, actor, plan_id)
    v = (
        (await s.execute(select(DeviceVerification).where(DeviceVerification.plan_id == p.id).order_by(DeviceVerification.verified_at.desc())))
        .scalars()
        .first()
    )
    return VerificationOut.model_validate(v) if v else None
