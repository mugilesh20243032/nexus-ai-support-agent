"""NEXUS device tools on the same MCP server as the ticket actions.

The MCP server is the security boundary for devices. It trusts nothing in the call. Before any side effect it checks:
  device scope   the device belongs to the organization named in the call
  allowlist      the action exists in the catalog, is executable, is R1/R2, and matches the stored plan and its parameters
  device         only simulated devices can be changed (real devices are read-only)
  approval       approved, for exactly this plan, action, device and organization, not expired, not yet consumed;
                 R2 needs a human approver (a policy authorization is not enough)
  idempotency    a repeated idempotency key returns the recorded result and changes nothing
There is no shell and no generic "run" tool.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import select

from ..config import get_settings
from ..db.models import Approval
from ..db.nexus_models import (
    Device,
    DeviceDiagnostic,
    DeviceMetric,
    DeviceVerification,
    Employee,
    EngineerAssignment,
    Incident,
    RemediationExecution,
    RemediationPlan,
    TechnicianTask,
)
from ..db.session import session_scope
from ..device_gateway import simulator
from ..device_gateway.actions import CATALOG
from ..device_gateway.adapters import Registry
from ..device_gateway.base import DeviceError
from .server import ToolDenied, mcp

_registry: Registry | None = None


def registry() -> Registry:
    global _registry
    if _registry is None:
        s = get_settings()
        _registry = Registry(s.host_probe_url, s.host_probe_token.get_secret_value() if s.host_probe_token else None, s.host_probe_timeout_s)
    return _registry


def set_registry(r: Registry | None) -> None:
    """Tests: swap adapters (e.g. a fake host probe)."""
    global _registry
    _registry = r


def _uuid(v: Any, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(v))
    except (TypeError, ValueError):
        raise ToolDenied(f"{what} is not a valid id") from None


async def _device(s, organization_id: str, device_id: str, *, for_update: bool = False) -> Device:
    d = await s.get(Device, _uuid(device_id, "device_id"), with_for_update=for_update)
    if d is None or d.organization_id != _uuid(organization_id, "organization_id"):
        raise ToolDenied(f"device {device_id} is not in organization {organization_id}")
    return d


def _fail(e: DeviceError) -> ToolError:
    return ToolError(f"FAILED: {e.code}: {e.message}")


# ---------------------------------------------------------------- R0 read-only diagnostics
async def _diagnose(
    section: str, organization_id: str, device_id: str, run_id: str | None, incident_id: str | None, params: dict | None = None
) -> dict:
    async with session_scope() as s:
        d = await _device(s, organization_id, device_id)
        adapter = registry().for_device(d)
        try:
            data = await adapter.execute_diagnostic(d, section, params)
        except DeviceError as e:
            s.add(
                DeviceDiagnostic(
                    device_id=d.id,
                    incident_id=_uuid(incident_id, "incident_id") if incident_id else None,
                    run_id=run_id,
                    diagnostic_type=section,
                    status="failed",
                    result={"error": e.code},
                    source=adapter.source,
                )
            )
            if e.code == "device_offline":
                d.status = "offline"
            raise _fail(e) from None
        now = datetime.now(UTC)
        d.last_seen_at = now
        if d.status == "offline" and d.environment != "simulated":
            d.status = "online"
        diag = DeviceDiagnostic(
            device_id=d.id,
            incident_id=_uuid(incident_id, "incident_id") if incident_id else None,
            run_id=run_id,
            diagnostic_type=section,
            status="completed",
            result={"data": data},
            source=adapter.source,
        )
        s.add(diag)
        if section == "health" and isinstance(data, dict):
            s.add(
                DeviceMetric(
                    device_id=d.id,
                    cpu_usage=data.get("cpu"),
                    memory_usage=data.get("memory"),
                    disk_usage=data.get("disk"),
                    battery=data.get("battery"),
                    source=adapter.source,
                )
            )
        await s.flush()
        return {"diagnostic_id": str(diag.id), "section": section, "source": adapter.source, "hostname": d.hostname, "data": data}


@mcp.tool(description="Read-only: device inventory (OS, model, CPU cores, memory, disk size).")
async def get_device_inventory(organization_id: str, device_id: str, run_id: str | None = None, incident_id: str | None = None) -> dict:
    return await _diagnose("inventory", organization_id, device_id, run_id, incident_id)


@mcp.tool(description="Read-only: CPU, memory, disk and battery usage and uptime. Records a metric sample.")
async def get_device_health(organization_id: str, device_id: str, run_id: str | None = None, incident_id: str | None = None) -> dict:
    return await _diagnose("health", organization_id, device_id, run_id, incident_id)


@mcp.tool(description="Read-only: top processes by memory with status.")
async def get_process_status(organization_id: str, device_id: str, run_id: str | None = None, incident_id: str | None = None) -> dict:
    return await _diagnose("processes", organization_id, device_id, run_id, incident_id)


@mcp.tool(description="Read-only: interface, gateway/internet reachability, VPN and Wi-Fi status.")
async def check_network(organization_id: str, device_id: str, run_id: str | None = None, incident_id: str | None = None) -> dict:
    return await _diagnose("network", organization_id, device_id, run_id, incident_id)


@mcp.tool(description="Read-only: DNS resolution check and configured DNS servers.")
async def check_dns(organization_id: str, device_id: str, run_id: str | None = None, incident_id: str | None = None) -> dict:
    return await _diagnose("dns", organization_id, device_id, run_id, incident_id)


@mcp.tool(description="Read-only: state of named OS services (or all known services on simulated devices).")
async def check_service_status(
    organization_id: str, device_id: str, names: list[str] | None = None, run_id: str | None = None, incident_id: str | None = None
) -> dict:
    return await _diagnose("services", organization_id, device_id, run_id, incident_id, {"names": names} if names else None)


@mcp.tool(description="Read-only: disk usage, free space and temporary files.")
async def get_disk_usage(organization_id: str, device_id: str, run_id: str | None = None, incident_id: str | None = None) -> dict:
    return await _diagnose("disk", organization_id, device_id, run_id, incident_id)


@mcp.tool(description="Read-only: endpoint protection, firewall and suspicious processes.")
async def get_security_posture(organization_id: str, device_id: str, run_id: str | None = None, incident_id: str | None = None) -> dict:
    return await _diagnose("security", organization_id, device_id, run_id, incident_id)


@mcp.tool(description="Read-only: pending OS updates and reboot requirement.")
async def get_update_status(organization_id: str, device_id: str, run_id: str | None = None, incident_id: str | None = None) -> dict:
    return await _diagnose("updates", organization_id, device_id, run_id, incident_id)


# ---------------------------------------------------------------- R1/R2 simulated remediation
async def _authorize(s, plan: RemediationPlan, approval_id: int, device: Device, org: uuid.UUID) -> Approval:
    appr = await s.get(Approval, approval_id, with_for_update=True)
    if appr is None:
        raise ToolDenied(f"no approval {approval_id}")
    if appr.action != plan.action_id or appr.plan_id != plan.id or appr.device_id != device.id or appr.organization_id != org:
        raise ToolDenied(f"approval {approval_id} is scoped to a different action, plan, device or organization")
    if appr.status == "consumed":
        raise ToolDenied(f"approval {approval_id} was already used")
    if appr.status != "approved":
        raise ToolDenied(f"approval {approval_id} is {appr.status}, not approved")
    if appr.expires_at is None or appr.expires_at <= datetime.now(UTC):
        raise ToolDenied(f"approval {approval_id} has expired")
    if plan.risk_level == "R2" and (appr.decided_by or "").startswith("policy:"):
        raise ToolDenied("R2 actions need a human approval; a policy authorization is not enough")
    return appr


async def _remediate(
    action_id: str, organization_id: str, device_id: str, plan_id: str, approval_id: int, idempotency_key: str, params: dict[str, Any]
) -> dict:
    org = _uuid(organization_id, "organization_id")
    if not idempotency_key or len(idempotency_key) > 120:
        raise ToolDenied("idempotency_key is required (max 120 characters)")
    async with session_scope() as s:
        done = (await s.execute(select(RemediationExecution).where(RemediationExecution.idempotency_key == idempotency_key))).scalar_one_or_none()
        if done is not None:  # a retry of a completed call: report it, never repeat the side effect
            if str(done.plan_id) != str(plan_id):
                raise ToolDenied("idempotency_key belongs to a different plan")
            return {"ok": done.status == "executed", "replayed": True, "execution_id": str(done.id), **done.result}
        action = CATALOG.get(action_id)
        if action is None or not action.executable or action.risk not in ("R1", "R2"):
            raise ToolDenied(f"{action_id} is not an allowlisted executable action")
        plan = await s.get(RemediationPlan, _uuid(plan_id, "plan_id"), with_for_update=True)
        if plan is None or plan.action_id != action_id or str(plan.device_id) != str(device_id):
            raise ToolDenied(f"plan {plan_id} does not authorize {action_id} on device {device_id}")
        inc = await s.get(Incident, plan.incident_id)
        if inc is None or inc.organization_id != org:
            raise ToolDenied(f"plan {plan_id} is not in organization {organization_id}")
        if {k: v for k, v in params.items() if v is not None} != {k: v for k, v in (plan.params or {}).items() if v is not None}:
            raise ToolDenied("parameters differ from the approved plan")
        if plan.status not in ("approved", "failed"):
            raise ToolDenied(f"plan {plan_id} is {plan.status}; only approved plans can be executed")
        device = await _device(s, organization_id, device_id, for_update=True)
        adapter = registry().for_device(device)
        if not adapter.can_remediate:
            raise ToolDenied("real device remediation is disabled; only simulated devices can be changed")
        appr = await _authorize(s, plan, approval_id, device, org)
        if (device.state or {}).get("fail_next_action"):  # simulated mid-action failure (test/eval scenario)
            st = dict(device.state)
            st.pop("fail_next_action")
            device.state = st
            plan.status = "failed"
            await s.commit()
            raise ToolError("FAILED: action_interrupted: the simulated action stopped halfway; nothing was changed")
        before = simulator.snapshot(device)
        try:
            out = await adapter.execute_remediation(device, action_id, plan.params or {})
        except DeviceError as e:
            raise _fail(e) from None
        device.state = out["state"]
        after = simulator.snapshot(device)
        now = datetime.now(UTC)
        appr.status, appr.consumed_at = "consumed", now
        plan.status = "executed"
        result = {"action_id": action_id, "note": out["note"], "execution_mode": "simulated"}
        ex = RemediationExecution(
            plan_id=plan.id,
            device_id=device.id,
            approval_id=appr.id,
            execution_mode="simulated",
            status="executed",
            result=result,
            before_state=before,
            after_state=after,
            idempotency_key=idempotency_key,
        )
        s.add(ex)
        await s.flush()
        return {"ok": True, "replayed": False, "execution_id": str(ex.id), **result}


@mcp.tool(description="R2, simulated: restart an allowlisted OS service. Requires a human approval for this plan and device.")
async def restart_simulated_service(organization_id: str, device_id: str, plan_id: str, approval_id: int, idempotency_key: str, service: str) -> dict:
    return await _remediate("restart_simulated_service", organization_id, device_id, plan_id, approval_id, idempotency_key, {"service": service})


@mcp.tool(description="R1, simulated: clear temporary files. Requires a policy or human authorization for this plan and device.")
async def clear_simulated_temp_files(organization_id: str, device_id: str, plan_id: str, approval_id: int, idempotency_key: str) -> dict:
    return await _remediate("clear_simulated_temp_files", organization_id, device_id, plan_id, approval_id, idempotency_key, {})


@mcp.tool(description="R2, simulated: reset DNS configuration. Requires a human approval for this plan and device.")
async def repair_simulated_dns(organization_id: str, device_id: str, plan_id: str, approval_id: int, idempotency_key: str) -> dict:
    return await _remediate("repair_simulated_dns", organization_id, device_id, plan_id, approval_id, idempotency_key, {})


@mcp.tool(description="R2, simulated: restart an application. Requires a human approval for this plan and device.")
async def restart_simulated_app(organization_id: str, device_id: str, plan_id: str, approval_id: int, idempotency_key: str, app: str) -> dict:
    return await _remediate("restart_simulated_app", organization_id, device_id, plan_id, approval_id, idempotency_key, {"app": app})


@mcp.tool(description="R1, simulated: reconnect the VPN client. Requires a policy or human authorization for this plan and device.")
async def reconnect_simulated_vpn(organization_id: str, device_id: str, plan_id: str, approval_id: int, idempotency_key: str) -> dict:
    return await _remediate("reconnect_simulated_vpn", organization_id, device_id, plan_id, approval_id, idempotency_key, {})


@mcp.tool(description="Read-only: compare the device's current state with the plan's intended state and record the result.")
async def verify_remediation(organization_id: str, device_id: str, plan_id: str, incident_id: str) -> dict:
    async with session_scope() as s:
        device = await _device(s, organization_id, device_id)
        plan = await s.get(RemediationPlan, _uuid(plan_id, "plan_id"), with_for_update=True)
        if plan is None or plan.device_id != device.id or str(plan.incident_id) != str(incident_id):
            raise ToolDenied(f"plan {plan_id} does not belong to this device and incident")
        adapter = registry().for_device(device)
        try:
            checks = await adapter.verify_action(device, plan.action_id, plan.params or {})
        except DeviceError as e:
            raise _fail(e) from None
        ok = bool(checks) and all(c["passed"] for c in checks)
        last = (
            (
                await s.execute(
                    select(RemediationExecution).where(RemediationExecution.plan_id == plan.id).order_by(RemediationExecution.created_at.desc())
                )
            )
            .scalars()
            .first()
        )
        v = DeviceVerification(
            incident_id=plan.incident_id,
            plan_id=plan.id,
            device_id=device.id,
            checks=checks,
            before_state=last.before_state if last else {},
            after_state=simulator.snapshot(device),
            success=ok,
        )
        s.add(v)
        plan.status = "verified" if ok else "unverified"
        await s.flush()
        return {"verification_id": str(v.id), "success": ok, "checks": checks}


# ---------------------------------------------------------------- technician simulator (engineer actions on simulated devices)
@mcp.tool(description="Simulated engineer fix from a technician playbook. Requires an accepted assignment of a simulated engineer.")
async def apply_simulated_engineer_fix(organization_id: str, device_id: str, task_id: str, fix_id: str) -> dict:
    org = _uuid(organization_id, "organization_id")
    async with session_scope() as s:
        task = await s.get(TechnicianTask, _uuid(task_id, "task_id"), with_for_update=True)
        if task is None:
            raise ToolDenied(f"task {task_id} not found")
        if (task.result or {}).get("fix_applied"):
            return {"ok": True, "replayed": True, **(task.result or {})}
        asg = await s.get(EngineerAssignment, task.assignment_id)
        inc = await s.get(Incident, task.incident_id)
        eng = await s.get(Employee, task.employee_id)
        if asg is None or asg.status != "accepted" or inc is None or inc.organization_id != org or str(inc.device_id) != str(device_id):
            raise ToolDenied("task has no accepted assignment for this device and organization")
        if eng is None or eng.id != asg.employee_id:
            raise ToolDenied("task does not belong to the assigned engineer")
        device = await _device(s, organization_id, device_id, for_update=True)
        if device.environment != "simulated":
            raise ToolDenied("engineer fixes are simulated; this device is real and read-only")
        before = simulator.snapshot(device)
        try:
            out = simulator.engineer_fix(device, fix_id)
        except DeviceError as e:
            raise _fail(e) from None
        device.state = out["state"]
        result = {"fix_applied": fix_id, "removed_faults": out["removed"], "simulated": True, "before": before, "after": simulator.snapshot(device)}
        task.result = {**(task.result or {}), **result}
        return {"ok": True, "replayed": False, **result}


@mcp.tool(description="Read-only: run named verification checks on a device (used after engineer work).")
async def verify_device_checks(organization_id: str, device_id: str, incident_id: str, checks: list[str]) -> dict:
    async with session_scope() as s:
        device = await _device(s, organization_id, device_id)
        inc = await s.get(Incident, _uuid(incident_id, "incident_id"))
        if inc is None or inc.organization_id != device.organization_id:
            raise ToolDenied("incident is not in this organization")
        if device.environment != "simulated":
            raise ToolDenied("post-repair checks are only defined for simulated devices")
        try:
            results = []
            for c in checks[:12]:  # "name" or "name:arg" (app or service)
                name, _, arg = c.partition(":")
                results.append(simulator.check(device, name, {"app": arg, "service": arg} if arg else {}))
        except DeviceError as e:
            raise _fail(e) from None
        ok = bool(results) and all(r["passed"] for r in results)
        v = DeviceVerification(
            incident_id=inc.id,
            device_id=device.id,
            checks=results,
            after_state=simulator.snapshot(device),
            success=ok,
            verified_by="technician_playbook",
        )
        s.add(v)
        await s.flush()
        return {"verification_id": str(v.id), "success": ok, "checks": results}
