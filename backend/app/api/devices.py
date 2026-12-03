from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.nexus import analyzers
from ..db.nexus_models import Device, DeviceDiagnostic, DeviceMetric, Employee, RemediationExecution, RemediationPlan
from ..db.session import get_session, session_scope
from ..device_gateway import simulator
from ..schemas.nexus import DeviceCreate, DeviceOut, DiagnosticOut, DiagnosticsRequest, MetricOut
from ..services import events
from ..shared.api import Page, PageParams, page_params
from ..shared.errors import AppError, Conflict, Forbidden
from ..tools.device_tools import READ_TOOLS, STANDARD_CHECKS, DeviceToolError
from .deps import write_guard
from .identity import Actor, authorized_device, current_actor, parse_uuid, same_org

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


def device_out(d: Device, owner_name: str | None = None) -> DeviceOut:
    o = DeviceOut.model_validate(d)
    o.owner_name, o.simulated = owner_name, d.environment == "simulated"
    return o


@router.get("", response_model=Page[DeviceOut])
async def list_devices(
    page: PageParams = Depends(page_params),
    actor: Actor = Depends(current_actor),
    s: AsyncSession = Depends(get_session, scope="function"),
    owner_id: str | None = None,
    status: str | None = None,
    q: str | None = Query(None, max_length=80),
):
    stmt = select(Device, Employee.name).outerjoin(Employee, Employee.id == Device.owner_id).where(Device.organization_id == actor.organization_id)
    if not actor.is_staff:
        stmt = stmt.where(Device.owner_id == actor.employee_id)
    elif owner_id:
        stmt = stmt.where(Device.owner_id == parse_uuid(owner_id, "owner_id"))
    if status:
        stmt = stmt.where(Device.status == status)
    if q:
        stmt = stmt.where(Device.hostname.ilike(f"%{q.replace('%', '')}%"))
    total = (await s.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await s.execute(stmt.order_by(Device.hostname).limit(page.limit).offset(page.offset))).all()
    return Page[DeviceOut](items=[device_out(d, n) for d, n in rows], total=total, limit=page.limit, offset=page.offset)


@router.post("", response_model=DeviceOut, status_code=201, dependencies=[write_guard()])
async def register_device(body: DeviceCreate, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    owner_id = body.owner_id or actor.employee_id
    if owner_id != actor.employee_id and actor.role != "it_manager":
        raise Forbidden("Only an IT manager can register a device for someone else")
    if body.environment != "simulated" and actor.role != "it_manager":
        raise Forbidden("Only an IT manager can register a real (host probe or container) device")
    owner = await s.get(Employee, owner_id)
    same_org(actor, owner, "Employee", owner_id)
    state = simulator.new_state(body.os_type, body.profile) if body.environment == "simulated" else {}
    d = Device(
        organization_id=actor.organization_id,
        owner_id=owner_id,
        hostname=body.hostname.upper(),
        os_type=body.os_type,
        os_version=body.os_version,
        model=body.model,
        environment=body.environment,
        state=state,
        status="offline" if body.profile == "offline" else "online",
    )
    s.add(d)
    try:
        await s.flush()
    except IntegrityError:
        raise Conflict(f"A device named {d.hostname} already exists in your organization") from None
    await events.emit(
        s,
        actor.organization_id,
        "device.registered",
        {"device_id": str(d.id), "hostname": d.hostname, "environment": d.environment, "by": actor.label},
    )
    await s.refresh(d)
    return device_out(d, owner.name if owner else None)


@router.get("/{device_id}", response_model=DeviceOut)
async def get_device(device_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    d = await authorized_device(s, actor, device_id)
    owner = await s.get(Employee, d.owner_id) if d.owner_id else None
    return device_out(d, owner.name if owner else None)


@router.get("/{device_id}/health")
async def device_health(
    device_id: str, request: Request, actor: Actor = Depends(current_actor), live: bool = True, limit: int = Query(30, ge=1, le=500)
):
    """Latest measurement (read live through MCP unless live=false) plus recent history. Offline devices return their last
    known values and the error, not a failure."""
    async with session_scope() as s:
        d = await authorized_device(s, actor, device_id)
        org, did, env = str(d.organization_id), str(d.id), d.environment
    current, error = None, None
    if live:
        try:
            current = await request.app.state.devices.read("health", org, did)
        except DeviceToolError as e:
            error = {"code": "device_offline" if e.offline else "diagnostic_failed", "message": e.message}
    async with session_scope() as s:
        rows = (
            (await s.execute(select(DeviceMetric).where(DeviceMetric.device_id == d.id).order_by(DeviceMetric.collected_at.desc()).limit(limit)))
            .scalars()
            .all()
        )
        d2 = await s.get(Device, d.id)
        return {
            "device_id": did,
            "environment": env,
            "status": d2.status if d2 else None,
            "source": "simulated" if env == "simulated" else "real",
            "current": current["data"] if current else None,
            "error": error,
            "history": [MetricOut.model_validate(r).model_dump() for r in reversed(rows)],
        }


@router.get("/{device_id}/diagnostics", response_model=Page[DiagnosticOut])
async def diagnostic_history(
    device_id: str,
    page: PageParams = Depends(page_params),
    actor: Actor = Depends(current_actor),
    s: AsyncSession = Depends(get_session, scope="function"),
    diagnostic_type: str | None = None,
):
    d = await authorized_device(s, actor, device_id)
    stmt = select(DeviceDiagnostic).where(DeviceDiagnostic.device_id == d.id)
    if diagnostic_type:
        stmt = stmt.where(DeviceDiagnostic.diagnostic_type == diagnostic_type)
    total = (await s.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await s.execute(stmt.order_by(DeviceDiagnostic.created_at.desc()).limit(page.limit).offset(page.offset))).scalars()
    return Page[DiagnosticOut](items=[DiagnosticOut.model_validate(r) for r in rows], total=total, limit=page.limit, offset=page.offset)


@router.post("/{device_id}/diagnostics", dependencies=[write_guard()])
async def run_diagnostics(device_id: str, body: DiagnosticsRequest, request: Request, actor: Actor = Depends(current_actor)):
    """Run read-only (R0) checks now. Returns raw results plus the diagnostic agents' findings."""
    checks = body.checks or list(STANDARD_CHECKS)
    bad = [c for c in checks if c not in READ_TOOLS]
    if bad:
        raise AppError("unknown_check", f"Unknown check(s): {', '.join(bad)}", 422, {"known": sorted(READ_TOOLS)})
    async with session_scope() as s:
        d = await authorized_device(s, actor, device_id)
        org, did, hostname = str(d.organization_id), str(d.id), d.hostname
    results: dict[str, dict] = {}
    for c in dict.fromkeys(checks):
        try:
            results[c] = await request.app.state.devices.read(c, org, did)
        except DeviceToolError as e:
            results[c] = {"error": e.message, "offline": e.offline}
            if e.offline:
                break
    snapshot = {k: v["data"] for k, v in results.items() if "data" in v}
    findings = analyzers.analyze(snapshot, hostname)
    async with session_scope() as s:
        await events.emit(
            s,
            actor.organization_id,
            "diagnostic.completed",
            {"device_id": did, "hostname": hostname, "checks": list(results), "findings": len(findings), "by": actor.label},
        )
    return {"device_id": did, "results": results, "findings": [f.model_dump() for f in findings]}


@router.get("/{device_id}/remediations")
async def device_remediations(device_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    d = await authorized_device(s, actor, device_id)
    plans = (
        (await s.execute(select(RemediationPlan).where(RemediationPlan.device_id == d.id).order_by(RemediationPlan.created_at.desc()).limit(50)))
        .scalars()
        .all()
    )
    execs: dict[Any, list[dict[str, Any]]] = {}
    if plans:
        for ex in (await s.execute(select(RemediationExecution).where(RemediationExecution.plan_id.in_([p.id for p in plans])))).scalars():
            execs.setdefault(ex.plan_id, []).append(
                {"id": str(ex.id), "status": ex.status, "mode": ex.execution_mode, "result": ex.result, "created_at": ex.created_at}
            )
    return [
        {
            "id": str(p.id),
            "incident_id": str(p.incident_id),
            "action_id": p.action_id,
            "issue_code": p.issue_code,
            "risk_level": p.risk_level,
            "status": p.status,
            "params": p.params,
            "created_at": p.created_at,
            "executions": execs.get(p.id, []),
        }
        for p in plans
    ]
