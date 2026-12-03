"""Operations views for the command center and analytics. Every number is computed from persisted rows."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.nexus.analyzers import AGENT_LABEL
from ..agents.nexus.graph import NODES
from ..db.models import AgentRun, Approval, RunEvent, ToolCall
from ..db.nexus_models import Conversation, Device, EngineerAssignment, Incident, NexusEvent, Organization, RemediationPlan, TechnicianTask
from ..db.session import get_session, session_scope
from ..schemas.nexus import SimulationIn
from ..services import events
from ..shared.api import poll_stream
from ..workforce import matching
from .deps import write_guard
from .identity import Actor, require_role, stream_actor

router = APIRouter(prefix="/api/v1/operations", tags=["operations"])
staff = require_role("engineer", "it_manager")
EVAL_RESULTS = Path(__file__).resolve().parents[3] / "evals" / "nexus_results.json"

LOGICAL_AGENTS = {
    "triage": "Triage Agent",
    "orchestrator": "Orchestrator",
    "diagnostics": "Diagnostics (specialists)",
    **AGENT_LABEL,
    "knowledge": "Knowledge Agent",
    "root_cause": "Root Cause Agent",
    "remediation": "Remediation Agent",
    "policy": "Risk Policy",
    "approval": "Human Approval",
    "verification": "Verification Agent",
    "assignment": "Assignment Agent",
    "communication": "Communication Agent",
}


@router.get("/overview")
async def overview(actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function")):
    org = actor.organization_id
    by_status = dict((await s.execute(select(Incident.status, func.count()).where(Incident.organization_id == org).group_by(Incident.status))).all())
    by_resolution = dict(
        (
            await s.execute(
                select(Incident.resolution, func.count())
                .where(Incident.organization_id == org, Incident.resolution.is_not(None))
                .group_by(Incident.resolution)
            )
        ).all()
    )
    by_category = dict(
        (
            await s.execute(
                select(Incident.category, func.count())
                .where(Incident.organization_id == org, Incident.category.is_not(None))
                .group_by(Incident.category)
            )
        ).all()
    )
    now = datetime.now(UTC)
    open_states = ("open", "diagnosing", "awaiting_approval", "remediating", "escalated", "assigned", "in_progress")
    breaches = (
        await s.execute(
            select(func.count())
            .select_from(Incident)
            .where(Incident.organization_id == org, Incident.status.in_(open_states), Incident.sla_due_at < now)
        )
    ).scalar_one()
    mttr = (
        await s.execute(
            select(func.avg(func.extract("epoch", Incident.resolved_at - Incident.created_at))).where(
                Incident.organization_id == org, Incident.resolved_at.is_not(None)
            )
        )
    ).scalar_one()
    pending = (
        await s.execute(select(func.count()).select_from(Approval).where(Approval.organization_id == org, Approval.status == "pending"))
    ).scalar_one()
    devices = dict((await s.execute(select(Device.status, func.count()).where(Device.organization_id == org).group_by(Device.status))).all())
    active_runs = (
        await s.execute(
            select(func.count())
            .select_from(AgentRun)
            .join(Incident, Incident.run_id == AgentRun.id)
            .where(Incident.organization_id == org, AgentRun.status.in_(("queued", "running")))
        )
    ).scalar_one()
    resolved = by_resolution.get("autonomous", 0) + by_resolution.get("engineer", 0)
    return {
        "incidents_by_status": by_status,
        "incidents_by_category": by_category,
        "open_incidents": sum(v for k, v in by_status.items() if k in open_states),
        "resolved_autonomously": by_resolution.get("autonomous", 0),
        "resolved_by_engineer": by_resolution.get("engineer", 0),
        "autonomous_resolution_rate": round(by_resolution.get("autonomous", 0) / resolved, 3) if resolved else None,
        "mean_time_to_resolve_s": round(float(mttr), 1) if mttr is not None else None,
        "sla_breaches": breaches,
        "pending_approvals": pending,
        "active_runs": active_runs,
        "devices_by_status": devices,
        "conversations_24h": (
            await s.execute(
                select(func.count())
                .select_from(Conversation)
                .where(Conversation.organization_id == org, Conversation.created_at > now - timedelta(hours=24))
            )
        ).scalar_one(),
    }


@router.get("/agents")
async def agents(actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function"), hours: int = Query(24, ge=1, le=720)):
    """Per logical agent: activity from persisted agent.* events. 'active' means a run is inside that agent's step right now."""
    since = datetime.now(UTC) - timedelta(hours=hours)
    agent_col = NexusEvent.payload["agent"].as_string()
    rows = (
        await s.execute(
            select(agent_col, NexusEvent.event_type, func.count(), func.max(NexusEvent.created_at))
            .where(
                NexusEvent.organization_id == actor.organization_id,
                NexusEvent.created_at > since,
                NexusEvent.event_type.in_(("agent.started", "agent.completed", "agent.failed", "diagnostic.completed")),
            )
            .group_by(agent_col, NexusEvent.event_type)
        )
    ).all()
    durations: dict[str, float] = dict(
        (
            await s.execute(
                select(agent_col, func.avg(NexusEvent.payload["duration_ms"].as_float()))
                .where(NexusEvent.organization_id == actor.organization_id, NexusEvent.created_at > since, NexusEvent.event_type == "agent.completed")
                .group_by(agent_col)
            )
        ).all()
    )
    running = (
        (
            await s.execute(
                select(AgentRun.current_node)
                .join(Incident, Incident.run_id == AgentRun.id)
                .where(Incident.organization_id == actor.organization_id, AgentRun.status == "running")
            )
        )
        .scalars()
        .all()
    )
    node_agent = {n: a for n, _, a in NODES}
    active = {node_agent.get(n or "") for n in running}
    stats: dict[str, dict] = {
        k: {
            "agent": k,
            "label": v,
            "started": 0,
            "completed": 0,
            "failed": 0,
            "last_at": None,
            "avg_ms": round(durations.get(k) or 0),
            "active": k in active,
        }
        for k, v in LOGICAL_AGENTS.items()
    }
    for agent, et, n, last in rows:
        if agent not in stats:
            continue
        key = {"agent.started": "started", "agent.completed": "completed", "agent.failed": "failed", "diagnostic.completed": "completed"}[et]
        stats[agent][key] += n
        if last and (stats[agent]["last_at"] is None or last.isoformat() > stats[agent]["last_at"]):
            stats[agent]["last_at"] = last.isoformat()
    topology = [
        ["orchestrator", "triage"],
        ["triage", "orchestrator"],
        ["orchestrator", "diagnostics"],
        ["diagnostics", "device_diagnostic"],
        ["diagnostics", "network"],
        ["diagnostics", "os"],
        ["diagnostics", "security"],
        ["diagnostics", "knowledge"],
        ["knowledge", "root_cause"],
        ["root_cause", "remediation"],
        ["remediation", "policy"],
        ["policy", "approval"],
        ["approval", "remediation"],
        ["remediation", "verification"],
        ["verification", "orchestrator"],
        ["orchestrator", "assignment"],
        ["assignment", "communication"],
        ["orchestrator", "communication"],
    ]
    return {"agents": list(stats.values()), "edges": topology, "window_hours": hours}


@router.get("/events/recent")
async def recent_events(
    actor: Actor = Depends(staff),
    s: AsyncSession = Depends(get_session, scope="function"),
    limit: int = Query(50, ge=1, le=500),
    incident_id: str | None = None,
):
    q = select(NexusEvent).where(NexusEvent.organization_id == actor.organization_id)
    if incident_id:
        from .identity import parse_uuid

        q = q.where(NexusEvent.incident_id == parse_uuid(incident_id))
    rows = (await s.execute(q.order_by(NexusEvent.seq.desc()).limit(limit))).scalars().all()
    return [events.to_contract(r) for r in reversed(rows)]


@router.get(
    "/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Organization-wide live operational stream"}},
)
async def stream(
    actor: Actor = Depends(stream_actor),
    after: int = Query(0, ge=0),
    follow: bool = Query(True, description="false: send what is stored so far, then close (no live tail)"),
    last_event_id: str | None = Header(default=None),
):
    if not actor.is_staff:
        from ..shared.errors import Forbidden

        raise Forbidden("The operations stream is for IT staff")
    org = actor.organization_id
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def fetch(a: int):
        async with session_scope() as s:
            return await events.events_after(s, org, a)

    async def drained() -> bool:  # live streams never finish; clients reconnect with Last-Event-ID
        return not follow

    return StreamingResponse(
        poll_stream(fetch, drained, start_after=start, max_seconds=600),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/engineers")
async def engineer_workload(actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function")):
    out = []
    for p in await matching.profiles(s, actor.organization_id):
        e = p.employee
        out.append(
            {
                "id": str(e.id),
                "name": e.name,
                "team": e.team,
                "availability": e.availability,
                "active": p.active,
                "capacity": e.max_concurrent,
                "utilization": round(p.active / max(e.max_concurrent, 1), 2),
                "completed": p.completed,
                "declined": p.declined,
                "history_score": p.history,
                "is_simulated": e.is_simulated,
            }
        )
    return out


@router.get("/simulation")
async def simulation(actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function")):
    org = await s.get(Organization, actor.organization_id)
    active = (
        await s.execute(
            select(func.count())
            .select_from(TechnicianTask)
            .join(Incident, Incident.id == TechnicianTask.incident_id)
            .where(Incident.organization_id == actor.organization_id, TechnicianTask.status == "active")
        )
    ).scalar_one()
    waiting = (
        await s.execute(
            select(func.count())
            .select_from(EngineerAssignment)
            .join(Incident, Incident.id == EngineerAssignment.incident_id)
            .where(Incident.organization_id == actor.organization_id, EngineerAssignment.status == "assigned")
        )
    ).scalar_one()
    sim_devices = (
        await s.execute(
            select(func.count()).select_from(Device).where(Device.organization_id == actor.organization_id, Device.environment == "simulated")
        )
    ).scalar_one()
    return {
        "mode": (org.settings or {}).get("simulation_mode", "automatic") if org else "automatic",
        "active_tasks": active,
        "awaiting_acceptance": waiting,
        "simulated_devices": sim_devices,
        "note": "Simulated engineers and devices are synthetic; nothing here is real employee activity.",
    }


@router.put("/simulation", dependencies=[write_guard()])
async def set_simulation(
    body: SimulationIn, actor: Actor = Depends(require_role("it_manager")), s: AsyncSession = Depends(get_session, scope="function")
):
    org = await s.get(Organization, actor.organization_id)
    assert org is not None
    org.settings = {**(org.settings or {}), "simulation_mode": body.mode}
    return {"mode": body.mode}


class OrgSettingsIn(BaseModel):
    autonomous_r1: bool | None = None
    approval_ttl_minutes: int | None = None
    accept_sla_minutes: int | None = None


@router.patch("/settings", dependencies=[write_guard()])
async def org_settings(
    body: OrgSettingsIn, actor: Actor = Depends(require_role("it_manager")), s: AsyncSession = Depends(get_session, scope="function")
):
    org = await s.get(Organization, actor.organization_id)
    assert org is not None
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    if "approval_ttl_minutes" in upd:
        upd["approval_ttl_minutes"] = max(1, min(240, upd["approval_ttl_minutes"]))
    if "accept_sla_minutes" in upd:
        upd["accept_sla_minutes"] = max(1, min(480, upd["accept_sla_minutes"]))
    org.settings = {**(org.settings or {}), **upd}
    return org.settings


@router.get("/analytics")
async def analytics(actor: Actor = Depends(staff), s: AsyncSession = Depends(get_session, scope="function")):
    org = actor.organization_id
    nexus_runs = select(Incident.run_id).where(Incident.organization_id == org, Incident.run_id.is_not(None))
    runs = dict((await s.execute(select(AgentRun.status, func.count()).where(AgentRun.id.in_(nexus_runs)).group_by(AgentRun.status))).all())
    tokens = (
        await s.execute(
            select(func.coalesce(func.sum(AgentRun.prompt_tokens), 0), func.coalesce(func.sum(AgentRun.completion_tokens), 0), func.count()).where(
                AgentRun.id.in_(nexus_runs)
            )
        )
    ).one()
    lat = (
        await s.execute(
            select(RunEvent.node, func.count(), func.avg(RunEvent.data["duration_ms"].as_float()), func.max(RunEvent.data["duration_ms"].as_float()))
            .where(RunEvent.run_id.in_(nexus_runs), RunEvent.type == "node", RunEvent.status == "completed")
            .group_by(RunEvent.node)
        )
    ).all()
    fails = dict(
        (
            await s.execute(
                select(RunEvent.node, func.count())
                .where(RunEvent.run_id.in_(nexus_runs), RunEvent.type == "node", RunEvent.status == "failed")
                .group_by(RunEvent.node)
            )
        ).all()
    )
    tools = (
        await s.execute(
            select(ToolCall.tool, ToolCall.status, func.count(), func.avg(ToolCall.duration_ms))
            .where(ToolCall.run_id.in_(nexus_runs))
            .group_by(ToolCall.tool, ToolCall.status)
        )
    ).all()
    approvals = dict((await s.execute(select(Approval.status, func.count()).where(Approval.organization_id == org).group_by(Approval.status))).all())
    by_policy = dict(
        (
            await s.execute(
                select(Approval.decided_by, func.count())
                .where(Approval.organization_id == org, and_(Approval.decided_by.is_not(None), Approval.decided_by.like("policy:%")))
                .group_by(Approval.decided_by)
            )
        ).all()
    )
    plans = dict(
        (
            await s.execute(
                select(RemediationPlan.status, func.count())
                .join(Incident, Incident.id == RemediationPlan.incident_id)
                .where(Incident.organization_id == org)
                .group_by(RemediationPlan.status)
            )
        ).all()
    )
    order = {n: i for i, (n, _, _) in enumerate(NODES)}
    evaluation = None
    if EVAL_RESULTS.exists():
        try:
            evaluation = json.loads(EVAL_RESULTS.read_text(encoding="utf-8")).get("summary")
        except ValueError:
            evaluation = None
    return {
        "runs_by_status": runs,
        "runs": tokens[2],
        "prompt_tokens": int(tokens[0]),
        "completion_tokens": int(tokens[1]),
        "node_latency": sorted(
            [{"node": n, "count": c, "avg_ms": round(a or 0), "max_ms": round(m or 0), "failures": fails.get(n, 0)} for n, c, a, m in lat],
            key=lambda x: order.get(x["node"], 99),
        ),
        "tool_calls": [{"tool": t, "status": st, "count": c, "avg_ms": round(a or 0)} for t, st, c, a in tools],
        "approvals_by_status": approvals,
        "policy_authorizations": by_policy,
        "plans_by_status": plans,
        "evaluation": evaluation,
    }
