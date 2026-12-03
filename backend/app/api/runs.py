from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.runner import RunManager
from ..db.models import AgentRun, Approval, Ticket, ToolCall
from ..db.nexus_models import Incident
from ..db.session import get_session, session_scope
from ..schemas.api import ApprovalDecision, ApprovalOut, RunOut, ToolCallOut
from ..services import audit
from ..shared.api import poll_stream
from ..shared.errors import Conflict, NotFound
from ..shared.tracing import trace_url
from .deps import runner, write_guard
from .identity import load_actor

router = APIRouter(prefix="/api/v1", tags=["runs", "approvals"])
TERMINAL = {"completed", "rejected", "failed", "insufficient_evidence", "escalated", "out_of_scope", "needs_input"}


async def _run_out(s: AsyncSession, run: AgentRun) -> RunOut:
    out = RunOut.model_validate(run)
    out.trace_url = trace_url(run.trace_id)
    pending = (await s.execute(select(Approval).where(Approval.run_id == run.id, Approval.status == "pending"))).scalars().first()
    out.pending_approval = ApprovalOut.model_validate(pending) if pending else None
    calls = (await s.execute(select(ToolCall).where(ToolCall.run_id == run.id).order_by(ToolCall.id))).scalars()
    out.tool_calls = [ToolCallOut.model_validate(c) for c in calls]
    return out


async def guard_nexus_run(s: AsyncSession, run: AgentRun, employee_id: str | None) -> None:
    """Ticket runs keep the original single-tenant contract. NEXUS runs carry device data, so they need an identity from the
    incident's organization (employees: only their own incidents); anything else looks like a missing run."""
    if run.kind != "nexus":
        return
    actor = await load_actor(s, employee_id)
    inc = (await s.execute(select(Incident).where(Incident.ticket_id == run.ticket_id))).scalars().first()
    if inc is None or inc.organization_id != actor.organization_id or (not actor.is_staff and inc.employee_id != actor.employee_id):
        raise NotFound("Run", run.id)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: str, s: AsyncSession = Depends(get_session, scope="function"), x_employee_id: str | None = Header(default=None)):
    run = await s.get(AgentRun, run_id)
    if run is None:
        raise NotFound("Run", run_id)
    await guard_nexus_run(s, run, x_employee_id)
    return await _run_out(s, run)


@router.get("/runs/{run_id}/events", response_class=StreamingResponse,
            responses={200: {"content": {"text/event-stream": {}}, "description": "Server-sent run events"}})
async def run_events(run_id: str, after: int = Query(0, ge=0), last_event_id: str | None = Header(default=None),
                     x_employee_id: str | None = Header(default=None), as_employee: str | None = None):
    """Real node events from the database, streamed as SSE. Reconnects resume via Last-Event-ID."""
    async with session_scope() as s:
        run = await s.get(AgentRun, run_id)
        if run is None:
            raise NotFound("Run", run_id)
        await guard_nexus_run(s, run, x_employee_id or as_employee)
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def fetch(a: int):
        async with session_scope() as s:
            return await audit.events_after(s, run_id, a)

    async def done() -> bool:
        async with session_scope() as s:
            run = await s.get(AgentRun, run_id)
            # waiting_approval is a pause, not an end: keep the stream open until the human decides
            return run is None or run.status in TERMINAL

    return StreamingResponse(poll_stream(fetch, done, start_after=start), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/runs/{run_id}/retry", status_code=202, dependencies=[write_guard()])
async def retry_run(
    run_id: str, request: Request, rm: RunManager = Depends(runner), x_employee_id: str | None = Header(default=None)
):
    async with session_scope() as s:
        run = await s.get(AgentRun, run_id)
        kind = run.kind if run else "support"
        if run is not None:
            await guard_nexus_run(s, run, x_employee_id)
    await (request.app.state.nexus if kind == "nexus" else rm).retry(run_id)
    return {"run_id": run_id, "status": "running"}


@router.get("/approvals", response_model=list[ApprovalOut])
async def list_approvals(status: str = "pending", s: AsyncSession = Depends(get_session, scope="function")):
    rows = (await s.execute(select(Approval, Ticket.subject, Ticket.urgency).join(Ticket, Ticket.id == Approval.ticket_id)
                            # device approvals are listed only by the org-scoped /remediations API
                            .where(Approval.status.in_(status.split(",")), Approval.plan_id.is_(None))
                            .order_by(Approval.created_at.desc()).limit(200))).all()
    out = []
    for a, subj, urg in rows:
        o = ApprovalOut.model_validate(a)
        o.ticket_subject, o.ticket_urgency = subj, urg
        out.append(o)
    return out


@router.get("/approvals/{approval_id}", response_model=ApprovalOut)
async def get_approval(approval_id: int, s: AsyncSession = Depends(get_session, scope="function")):
    a = await s.get(Approval, approval_id)
    if a is None or a.plan_id is not None:          # NEXUS device approvals are only visible through the org-scoped API
        raise NotFound("Approval", approval_id)
    return ApprovalOut.model_validate(a)


@router.post("/approvals/{approval_id}/decision", response_model=ApprovalOut, dependencies=[write_guard()])
async def decide(approval_id: int, body: ApprovalDecision, rm: RunManager = Depends(runner)):
    """Record the human decision first (durable, audited), then resume the paused workflow."""
    async with session_scope() as s:
        a = await s.get(Approval, approval_id, with_for_update=True)
        if a is None:
            raise NotFound("Approval", approval_id)
        if a.plan_id is not None:
            raise Conflict("Device actions are decided through /api/v1/remediations/{plan_id}/approve or /reject (identity-checked)",
                           {"plan_id": str(a.plan_id)})
        if a.status != "pending":
            raise Conflict(f"Approval {approval_id} is already {a.status}")
        run = await s.get(AgentRun, a.run_id, with_for_update=True)
        if run is None or run.status != "waiting_approval":
            raise Conflict(f"Run {a.run_id} is not waiting for this approval")
        a.status = "approved" if body.decision == "approve" else "rejected"
        a.decided_by, a.decision_note, a.decided_at = body.approver, body.note, datetime.now(UTC)
        await audit.record(s, a.ticket_id, "approval_decided", f"user:{body.approver}",
                           {"approval_id": a.id, "action": a.action, "decision": body.decision, "note": body.note}, run_id=a.run_id)
        await audit.run_event(s, a.run_id, "approval", "human_approval", a.status, approval_id=a.id, approver=body.approver)
        out = ApprovalOut.model_validate(a)
        run_id = a.run_id
    await rm.resume(run_id, {"decision": body.decision, "approver": body.approver, "note": body.note})
    return out
