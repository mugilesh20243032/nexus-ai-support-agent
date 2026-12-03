"""NEXUS LangGraph workflow (a second graph next to the original ticket workflow; same checkpointer, runs table and approvals).

identify -> triage -> plan_investigation -> run_diagnostics -> retrieve_knowledge -> determine_root_cause -> plan_remediation
  -> [per plan: authorize (policy) -> human_approval? -> execute_remediation -> verify_remediation] -> decide_outcome
  -> escalate_incident? (skill-based assignment) -> communicate -> finalize

Model calls: triage and root cause only. Everything that grants permission or changes state is deterministic.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import wraps
from typing import Any, TypedDict

from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import select

from ...config import Settings
from ...db.models import AgentRun, Approval, Ticket
from ...db.nexus_models import ChatMessage, Conversation, Device, DiagnosticReport, Employee, Incident, Organization, RemediationPlan
from ...db.session import session_scope
from ...device_gateway.actions import CATALOG, ISSUE_SKILLS, SECURITY_ISSUES, action_for
from ...schemas.agent import Evidence
from ...services import audit, events
from ...services import incidents as incident_svc
from ...shared.errors import AppError
from ...shared.llm import LLMClient, LLMError
from ...shared.logging import get_logger
from ...tools.device_tools import DeviceToolError, DeviceTools
from ...tools.knowledge_search import KnowledgeBase, RetrievalError
from ...workforce import assignment as assignment_svc
from . import analyzers, policy, prompts
from .schemas import RootCause, Triage

log = get_logger("nexus")


class NexusState(TypedDict, total=False):
    run_id: str
    session_id: str  # conversation id
    organization_id: str
    employee_id: str
    device_id: str | None
    incident_id: str
    ticket_id: int
    message: str
    conversation: list[dict[str, Any]]
    device: dict[str, Any] | None
    triage: dict[str, Any]
    issue_summary: str
    category: str
    severity: str
    plan: dict[str, Any]
    diagnostics: dict[str, Any]
    findings: list[dict[str, Any]]
    checks_failed: list[str]
    device_offline: bool
    evidence: list[dict[str, Any]]
    knowledge_status: str
    root_cause: dict[str, Any]
    plans: list[dict[str, Any]]
    plan_index: int
    policy_outcome: str
    approval_id: int | None
    decision: str | None
    execution_results: list[dict[str, Any]]
    verification_results: list[dict[str, Any]]
    assigned_engineer_id: str | None
    current_stage: str
    errors: list[str]
    retry_count: int
    resolution_status: str  # resolved | escalated | out_of_scope | needs_device | insufficient_evidence
    reply: str


PUBLIC_KEYS = (
    "device",
    "triage",
    "plan",
    "diagnostics",
    "findings",
    "checks_failed",
    "device_offline",
    "evidence",
    "knowledge_status",
    "root_cause",
    "plans",
    "execution_results",
    "verification_results",
    "assigned_engineer_id",
    "resolution_status",
    "reply",
    "errors",
    "incident_id",
    "session_id",
    "policy_outcome",
    "approval_id",
    "decision",
)

NODES = [
    ("identify", "Identify employee & device", "orchestrator"),
    ("triage", "Triage", "triage"),
    ("plan_investigation", "Plan investigation", "orchestrator"),
    ("run_diagnostics", "Specialist diagnostics", "diagnostics"),
    ("retrieve_knowledge", "Knowledge retrieval", "knowledge"),
    ("determine_root_cause", "Root cause", "root_cause"),
    ("plan_remediation", "Remediation plan", "remediation"),
    ("authorize", "Risk & authorization policy", "policy"),
    ("human_approval", "Human approval", "approval"),
    ("execute_remediation", "Execute via MCP", "remediation"),
    ("verify_remediation", "Verify outcome", "verification"),
    ("decide_outcome", "Decide outcome", "orchestrator"),
    ("escalate_incident", "Escalate & assign engineer", "assignment"),
    ("communicate", "Reply to employee", "communication"),
    ("finalize", "Finalize", "orchestrator"),
]
AGENT_OF = {n: a for n, _, a in NODES}
TERMINAL = {"completed", "escalated", "out_of_scope", "needs_input", "failed", "insufficient_evidence", "rejected"}

INVESTIGATE = {
    "performance": ["device_diagnostic", "os"],
    "storage": ["device_diagnostic"],
    "network": ["network"],
    "vpn": ["network"],
    "application": ["os", "device_diagnostic"],
    "os_service": ["os"],
    "security": ["security"],
    "hardware": ["device_diagnostic"],
    "access": [],
    "other": ["device_diagnostic", "network", "os", "security"],
}
# Deterministic hints from the employee's own words. Triage is a model reading untrusted text, so a misleading message can
# mislabel the category; read-only checks are cheap, so any agent the words point at also runs.
KEYWORD_AGENTS = {
    "network": ("vpn", "wifi", "wi-fi", "internet", "website", "dns", "network", "connect"),
    "os": ("print", "service", "crash", "freez", "update", "app"),
    "device_diagnostic": ("slow", "disk", "space", "memory", "battery", "hot"),
}
ISSUE_PRIORITY = [
    "malware_suspected",
    "security_protection_disabled",
    "vpn_certificate_invalid",
    "vpn_session_dropped",
    "dns_resolution_failure",
    "weak_wifi",
    "application_crash",
    "high_memory_app",
    "high_cpu_process",
    "service_stopped",
    "disk_space_low",
    "pending_os_updates",
]


@dataclass
class NexusDeps:
    llm: LLMClient
    kb: KnowledgeBase
    devices: DeviceTools
    settings: Settings


def _u(v: Any) -> uuid.UUID | None:
    return uuid.UUID(str(v)) if v else None


async def _emit(s, state: NexusState, event_type: str, data: dict[str, Any]) -> None:
    await events.emit(
        s,
        uuid.UUID(str(state["organization_id"])),
        event_type,
        data,
        incident_id=_u(state.get("incident_id")),  # type: ignore[arg-type]
        conversation_id=_u(state.get("session_id")),
        run_id=state["run_id"],
    )


async def _say(s, state: NexusState, text: str, meta: dict[str, Any]) -> None:
    if state.get("session_id"):
        s.add(ChatMessage(conversation_id=_u(state["session_id"]), sender="assistant", content=text, meta=meta))
        await _emit(s, state, "conversation.message.sent", {"text": text[:400], **meta})


async def _usage(run_id: str, res: Any) -> None:
    async with session_scope() as s:
        run = await s.get(AgentRun, run_id)
        if run:
            run.prompt_tokens += res.usage.prompt_tokens
            run.completion_tokens += res.usage.completion_tokens
            run.model = res.model


def safe_error(e: Exception) -> str:
    return e.message if isinstance(e, AppError) else f"Unexpected {type(e).__name__} while running this step."


def step(name: str):
    agent = AGENT_OF[name]

    def deco(fn):
        @wraps(fn)
        async def wrapper(state: NexusState) -> dict:
            run_id = state["run_id"]
            async with session_scope() as s:
                run = await s.get(AgentRun, run_id)
                if run:
                    run.current_node, run.status = name, "running"
                await audit.run_event(s, run_id, "node", name, "running")
                await _emit(s, state, "agent.started", {"agent": agent, "step": name})
            t0 = time.perf_counter()
            try:
                out = await fn(state) or {}
            except GraphInterrupt:
                async with session_scope() as s:
                    run = await s.get(AgentRun, run_id)
                    if run:
                        run.status = "waiting_approval"  # the pause is durable: the decision endpoint checks this
                    await audit.run_event(
                        s,
                        run_id,
                        "node",
                        name,
                        "waiting_approval",
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                        summary="Waiting for a human decision",
                    )
                raise
            except Exception as e:
                async with session_scope() as s:
                    await audit.run_event(s, run_id, "node", name, "failed", duration_ms=int((time.perf_counter() - t0) * 1000), error=safe_error(e))
                    await _emit(s, state, "agent.failed", {"agent": agent, "step": name, "error": safe_error(e)})
                raise
            summary = out.pop("_summary", None)
            ms = int((time.perf_counter() - t0) * 1000)
            async with session_scope() as s:
                run = await s.get(AgentRun, run_id)
                if run:
                    merged = dict(run.result or {})
                    merged.update({k: out[k] for k in PUBLIC_KEYS if k in out})
                    run.result = merged
                await audit.run_event(s, run_id, "node", name, "completed", duration_ms=ms, summary=summary)
                await _emit(s, state, "agent.completed", {"agent": agent, "step": name, "summary": summary, "duration_ms": ms})
            return out

        return wrapper

    return deco


def build_nexus_graph(deps: NexusDeps) -> StateGraph:
    cfg = deps.settings

    # ------------------------------------------------------------ identify
    @step("identify")
    async def identify(state: NexusState) -> dict:
        async with session_scope() as s:
            emp = await s.get(Employee, _u(state["employee_id"]))
            if emp is None or str(emp.organization_id) != state["organization_id"]:
                raise AppError("identity_mismatch", "The employee is not in this organization", 403)
            dev = await s.get(Device, _u(state.get("device_id"))) if state.get("device_id") else None
            if dev is None:
                owned = list((await s.execute(select(Device).where(Device.owner_id == emp.id))).scalars())
                dev = owned[0] if len(owned) == 1 else None
            if dev is not None and (dev.organization_id != emp.organization_id or (dev.owner_id != emp.id and emp.role == "employee")):
                raise AppError("device_not_authorized", "That device is not assigned to this employee", 403)
            if dev is None:
                return {"device": None, "resolution_status": "needs_device", "_summary": "No device selected and more than one is registered"}
            inc = await s.get(Incident, _u(state["incident_id"]))
            if inc:
                inc.device_id = dev.id
                await incident_svc.set_status(s, inc, "diagnosing", run_id=state["run_id"])
            d = {
                "id": str(dev.id),
                "hostname": dev.hostname,
                "os_type": dev.os_type,
                "os_version": dev.os_version,
                "environment": dev.environment,
                "status": dev.status,
                "simulated": dev.environment == "simulated",
            }
        return {
            "device_id": d["id"],
            "device": d,
            "_summary": f"{emp.name} on {d['hostname']} ({'simulated' if d['simulated'] else 'real, read-only'})",
        }

    # ------------------------------------------------------------ triage
    @step("triage")
    async def triage(state: NexusState) -> dict:
        res = await deps.llm.complete_structured(
            prompts.triage_messages(state["message"], state.get("conversation") or [], state.get("device")), Triage, name="nexus_triage"
        )
        await _usage(state["run_id"], res)
        t: Triage = res.output
        async with session_scope() as s:
            inc = await s.get(Incident, _u(state["incident_id"]))
            if inc:
                inc.category, inc.severity = t.category, t.severity
                inc.title = (t.summary or inc.title)[:200]
            if state.get("ticket_id"):
                tk = await s.get(Ticket, state["ticket_id"])
                if tk:
                    tk.urgency, tk.severity = t.urgency, t.severity
                await audit.record(s, state["ticket_id"], "classified", "agent:triage", t.model_dump(), run_id=state["run_id"])
        out: dict[str, Any] = {
            "triage": t.model_dump(),
            "category": t.category,
            "severity": t.severity,
            "issue_summary": t.summary,
            "_summary": f"{t.category}{' + ' + ', '.join(t.secondary_categories) if t.secondary_categories else ''} · {t.severity} · "
            f"{'in scope' if t.in_scope else 'not an IT request'}",
        }
        if not t.in_scope:
            out["resolution_status"] = "out_of_scope"
        return out

    # ------------------------------------------------------------ plan investigation (orchestrator)
    @step("plan_investigation")
    async def plan_investigation(state: NexusState) -> dict:
        t = state["triage"]
        agents: list[str] = ["device_diagnostic", "security"]
        for c in [t["category"], *t.get("secondary_categories", [])]:
            agents += INVESTIGATE.get(c, [])
        text = (state.get("message") or "").lower()
        agents += [a for a, words in KEYWORD_AGENTS.items() if any(w in text for w in words)]
        agents = [a for a in analyzers.AGENTS if a in agents]  # stable order, no duplicates
        checks = list(dict.fromkeys(["inventory", *[c for a in agents for c in analyzers.AGENT_CHECKS[a]]]))
        plan = {
            "agents": agents,
            "checks": checks,
            "reason": f"category {t['category']}" + (f" + {', '.join(t['secondary_categories'])}" if t.get("secondary_categories") else ""),
        }
        return {"plan": plan, "current_stage": "diagnosing", "_summary": f"{len(agents)} specialist agents, {len(checks)} read-only checks"}

    # ------------------------------------------------------------ specialist diagnostics (R0 tools via MCP)
    @step("run_diagnostics")
    async def run_diagnostics(state: NexusState) -> dict:
        d, p = state["device"] or {}, state["plan"]
        snap: dict[str, Any] = {}
        failed: list[str] = []
        offline = False
        unreachable = 0
        for check in p["checks"]:
            try:
                r = await deps.devices.read(
                    check,
                    state["organization_id"],
                    d["id"],
                    run_id=state["run_id"],
                    ticket_id=state.get("ticket_id"),
                    incident_id=state["incident_id"],
                )
                snap[check] = r["data"]
            except DeviceToolError as e:
                failed.append(check)
                if e.offline:
                    offline = True
                    break
                if e.unavailable:
                    unreachable += 1
        if unreachable and unreachable == len(failed) and not snap:
            raise AppError("tool_failed", "The device tool server is unreachable; retry when it is back.", 502)
        findings = analyzers.analyze(snap, d.get("hostname", ""), p["agents"])
        outputs = {a: analyzers.agent_output(a, findings, list(snap), failed) for a in p["agents"]}
        async with session_scope() as s:
            for a, o in outputs.items():
                s.add(
                    DiagnosticReport(
                        incident_id=_u(state["incident_id"]),
                        run_id=state["run_id"],
                        agent_name=a,
                        status=o["status"],
                        findings=o["findings"],
                        confidence=o["confidence"],
                        evidence=o["evidence"],
                    )
                )
                await _emit(
                    s,
                    state,
                    "diagnostic.completed",
                    {
                        "agent": a,
                        "issue": o["issue"],
                        "findings": len(o["findings"]),
                        "status": o["status"],
                        "source": "simulated" if d.get("simulated") else "real",
                    },
                )
        crit = sum(f.severity == "critical" for f in findings)
        return {
            "diagnostics": outputs,
            "findings": [f.model_dump() for f in findings],
            "checks_failed": failed,
            "device_offline": offline,
            "_summary": "Device offline: diagnostics stopped"
            if offline
            else f"{len(findings)} finding(s), {crit} critical; {len(snap)} checks ok" + (f", {len(failed)} failed" if failed else ""),
        }

    # ------------------------------------------------------------ knowledge (RAG over the IT runbooks)
    @step("retrieve_knowledge")
    async def retrieve_knowledge(state: NexusState) -> dict:
        t = state["triage"]
        q = " ".join([t.get("summary", ""), *t.get("symptoms", []), *(f["summary"] for f in state.get("findings", [])[:6])])[:1500]
        try:
            ev = await deps.kb.search(q, top_k=cfg.retrieval_top_k, min_score=cfg.nexus_min_score, domain="it")
            status = "ok" if ev else "insufficient"
        except RetrievalError:
            ev, status = [], "unavailable"
        return {
            "evidence": [e.model_dump() for e in ev],
            "knowledge_status": status,
            "_summary": (f"{len(ev)} source(s): " + ", ".join(sorted({e.title for e in ev})))
            if ev
            else (
                "Knowledge base unavailable: continuing on device evidence only"
                if status == "unavailable"
                else f"No runbook above the {cfg.nexus_min_score} relevance threshold"
            ),
        }

    # ------------------------------------------------------------ root cause (model proposes, evidence check decides)
    @step("determine_root_cause")
    async def determine_root_cause(state: NexusState) -> dict:
        findings = {f["id"]: f for f in state.get("findings", [])}
        chunk_ids = {e["chunk_id"] for e in state.get("evidence", [])}
        issues: list[dict[str, Any]] = []
        summary, explanation, method, note = "", "", "llm", None
        if any(f["suggests"] for f in findings.values()):
            try:
                res = await deps.llm.complete_structured(
                    prompts.root_cause_messages(
                        state["message"], state["triage"], list(findings.values()), [Evidence(**e) for e in state.get("evidence", [])]
                    ),
                    RootCause,
                    name="nexus_root_cause",
                )
                await _usage(state["run_id"], res)
                rc: RootCause = res.output
                summary, explanation = rc.summary, rc.employee_explanation
                for i in rc.issues:
                    cited = [findings[f] for f in i.finding_ids if f in findings]
                    support = [f for f in cited if i.issue_code in f["suggests"]]
                    if not support:  # not grounded in a measured finding: dropped
                        continue
                    params: dict[str, Any] = next((f["params"] for f in support if f["params"]), {})
                    issues.append(
                        {
                            "issue_code": i.issue_code,
                            "params": params,
                            "finding_ids": [f["id"] for f in support],
                            "chunk_ids": [c for c in i.chunk_ids if c in chunk_ids],
                            "explanation": i.explanation,
                            "confidence": i.confidence,
                            "method": "llm",
                            "status": "open",
                        }
                    )
            except LLMError as e:
                method, note = "rules", f"model unavailable ({e.code}); root cause from the diagnostic rules only"
        # every warning/critical finding must be accounted for: what the model missed is added from the rules, marked as such
        covered = {fid for i in issues for fid in i["finding_ids"]}
        for f in findings.values():
            if f["severity"] in ("warning", "critical") and f["suggests"] and f["id"] not in covered:
                issues.append(
                    {
                        "issue_code": f["suggests"][0],
                        "params": f["params"],
                        "finding_ids": [f["id"]],
                        "chunk_ids": [],
                        "explanation": f["summary"],
                        "confidence": 0.6,
                        "method": "rules",
                        "status": "open",
                    }
                )
        merged: dict[tuple, dict[str, Any]] = {}
        for it in issues:
            key = (it["issue_code"], tuple(sorted(it["params"].items())))
            if key in merged:
                merged[key]["finding_ids"] = sorted(set(merged[key]["finding_ids"]) | set(it["finding_ids"]))
                merged[key]["chunk_ids"] = sorted(set(merged[key]["chunk_ids"]) | set(it["chunk_ids"]))
            else:
                merged[key] = it
        issues = sorted(merged.values(), key=lambda it: ISSUE_PRIORITY.index(it["issue_code"]))
        if not summary:
            summary = "; ".join(i["explanation"] for i in issues) or "The diagnostics found no device fault that explains the report."
        if not explanation:
            explanation = (
                "I checked your device and found: " + "; ".join(findings[i["finding_ids"][0]]["summary"] for i in issues) + "."
                if issues
                else "I checked your device and could not find a fault that explains this."
            )
        root = {
            "issues": issues,
            "summary": summary,
            "employee_explanation": explanation,
            "method": method,
            "note": note,
            "evidence_sufficient": bool(issues),
        }
        async with session_scope() as s:
            inc = await s.get(Incident, _u(state["incident_id"]))
            if inc:
                inc.root_cause = root
            s.add(
                DiagnosticReport(
                    incident_id=_u(state["incident_id"]),
                    run_id=state["run_id"],
                    agent_name="root_cause",
                    findings=issues,
                    confidence=max((i["confidence"] for i in issues), default=None),
                    evidence=sorted({f for i in issues for f in i["finding_ids"]} | {c for i in issues for c in i["chunk_ids"]}),
                )
            )
        return {"root_cause": root, "_summary": ", ".join(i["issue_code"] for i in issues) or "no grounded root cause"}

    # ------------------------------------------------------------ remediation planning (catalog only)
    @step("plan_remediation")
    async def plan_remediation(state: NexusState) -> dict:
        plans: list[dict[str, Any]] = []
        async with session_scope() as s:
            for i in state["root_cause"]["issues"]:
                a = action_for(i["issue_code"])
                if a is None:
                    continue
                params = {k: i["params"][k] for k in a.params if k in i["params"]}
                if any(p["action_id"] == a.id and p["params"] == params for p in plans):
                    continue
                rp = RemediationPlan(
                    incident_id=_u(state["incident_id"]),
                    device_id=_u(state["device_id"]),
                    run_id=state["run_id"],
                    issue_code=i["issue_code"],
                    action_id=a.id,
                    params=params,
                    risk_level=a.risk,
                    plan={
                        "title": a.title + (f": {next(iter(params.values()))}" if params else ""),
                        "impact": a.impact,
                        "prerequisites": list(a.prerequisites),
                        "expected_state": list(a.expected),
                        "finding_ids": i["finding_ids"],
                        "chunk_ids": i["chunk_ids"],
                        "executable": a.executable,
                    },
                    rollback_plan={"steps": list(a.rollback)},
                    status="proposed",
                )
                s.add(rp)
                await s.flush()
                plans.append(
                    {
                        "plan_id": str(rp.id),
                        "action_id": a.id,
                        "issue_code": i["issue_code"],
                        "params": params,
                        "risk": a.risk,
                        "title": rp.plan["title"],
                        "status": "proposed",
                    }
                )
                await _emit(s, state, "remediation.proposed", {"plan_id": str(rp.id), "action_id": a.id, "risk": a.risk, "title": rp.plan["title"]})
        order = {"R1": 0, "R2": 1, "R3": 2}
        plans.sort(key=lambda p: order[p["risk"]])
        return {
            "plans": plans,
            "plan_index": 0,
            "_summary": f"{len(plans)} plan(s): " + ", ".join(f"{p['action_id']} ({p['risk']})" for p in plans)
            if plans
            else "No catalog action fits",
        }

    # ------------------------------------------------------------ policy
    @step("authorize")
    async def authorize(state: NexusState) -> dict:
        plans = [dict(p) for p in state["plans"]]
        p = plans[state["plan_index"]]
        open_codes = {i["issue_code"] for i in state["root_cause"]["issues"] if i["status"] != "resolved"}
        async with session_scope() as s:
            org = await s.get(Organization, _u(state["organization_id"]))
            settings = dict(org.settings or {}) if org else {}
            d = policy.decide(
                p["action_id"], device_environment=(state["device"] or {}).get("environment", "?"), open_issue_codes=open_codes, org_settings=settings
            )
            rp = await s.get(RemediationPlan, _u(p["plan_id"]), with_for_update=True)
            assert rp is not None
            rp.policy = d.as_dict()
            approval_id = None
            if d.outcome == "blocked":
                rp.status = p["status"] = "blocked"
                await _emit(s, state, "remediation.blocked", {"plan_id": p["plan_id"], "action_id": p["action_id"], "reason": d.reason})
            else:
                ttl = int(settings.get("approval_ttl_minutes", cfg.approval_ttl_minutes))
                appr = Approval(
                    run_id=state["run_id"],
                    ticket_id=state["ticket_id"],
                    action=p["action_id"],
                    organization_id=_u(state["organization_id"]),
                    device_id=_u(state["device_id"]),
                    plan_id=_u(p["plan_id"]),
                    risk_level=p["risk"],
                    expires_at=datetime.now(UTC) + timedelta(minutes=ttl),
                    payload={
                        "title": rp.plan["title"],
                        "impact": rp.plan["impact"],
                        "rollback": rp.rollback_plan,
                        "params": p["params"],
                        "device": (state["device"] or {}).get("hostname"),
                        "reason": d.reason,
                    },
                )
                if d.outcome == "auto":
                    appr.status, appr.decided_by, appr.decided_at = "approved", "policy:autonomous-r1", datetime.now(UTC)
                    rp.status = p["status"] = "approved"
                else:
                    rp.status = p["status"] = "awaiting_approval"
                s.add(appr)
                await s.flush()
                rp.approval_id = approval_id = appr.id
                await audit.record(
                    s,
                    state["ticket_id"],
                    "approval_requested" if d.outcome == "approval" else "approval_decided",
                    "policy",
                    {"approval_id": appr.id, "action": p["action_id"], "risk": p["risk"], "outcome": d.outcome},
                    run_id=state["run_id"],
                )
                if d.outcome == "auto":
                    await _emit(
                        s,
                        state,
                        "approval.granted",
                        {"approval_id": appr.id, "plan_id": p["plan_id"], "by": "policy:autonomous-r1", "risk": p["risk"]},
                    )
                else:
                    inc = await s.get(Incident, _u(state["incident_id"]))
                    if inc:
                        await incident_svc.set_status(s, inc, "awaiting_approval", run_id=state["run_id"])
                    conv = await s.get(Conversation, _u(state.get("session_id"))) if state.get("session_id") else None
                    if conv:
                        conv.status = "waiting_approval"
                    run = await s.get(AgentRun, state["run_id"])
                    if run:
                        run.status = "waiting_approval"
                    await audit.run_event(
                        s, state["run_id"], "approval", "human_approval", "waiting_approval", approval_id=appr.id, action=p["action_id"]
                    )
                    await _emit(
                        s,
                        state,
                        "approval.required",
                        {
                            "approval_id": appr.id,
                            "plan_id": p["plan_id"],
                            "action_id": p["action_id"],
                            "risk": p["risk"],
                            "title": rp.plan["title"],
                            "expires_at": appr.expires_at.isoformat() if appr.expires_at else None,
                        },
                    )
                    await _say(
                        s,
                        state,
                        f"To fix this I'd like to: {rp.plan['title']} on {(state['device'] or {}).get('hostname')}. "
                        f"{rp.plan['impact']} This needs a human approval ({p['risk']}); you or IT can approve it.",
                        {"kind": "approval_request", "approval_id": appr.id, "plan_id": p["plan_id"], "risk": p["risk"]},
                    )
        return {
            "plans": plans,
            "policy_outcome": d.outcome,
            "approval_id": approval_id,
            "decision": None,
            "_summary": f"{p['action_id']}: {d.outcome} ({d.reason})",
        }

    @step("human_approval")
    async def human_approval(state: NexusState) -> dict:
        decision = interrupt({"approval_id": state["approval_id"], "plan_id": state["plans"][state["plan_index"]]["plan_id"]})
        verdict = decision.get("decision") if isinstance(decision, dict) else None
        if verdict not in ("approve", "reject", "expired"):
            raise AppError("bad_decision", "Decision must be approve, reject or expired", 400)
        plans = [dict(p) for p in state["plans"]]
        p = plans[state["plan_index"]]
        async with session_scope() as s:
            conv = await s.get(Conversation, _u(state.get("session_id"))) if state.get("session_id") else None
            if conv:
                conv.status = "diagnosing"
            inc = await s.get(Incident, _u(state["incident_id"]))
            if verdict != "approve":
                rp = await s.get(RemediationPlan, _u(p["plan_id"]))
                if rp:
                    rp.status = p["status"] = "rejected" if verdict == "reject" else "expired"
            elif inc:
                await incident_svc.set_status(s, inc, "remediating", run_id=state["run_id"])
            await _emit(
                s,
                state,
                {"approve": "approval.granted", "reject": "approval.rejected", "expired": "approval.expired"}[verdict],
                {"approval_id": state["approval_id"], "plan_id": p["plan_id"], "by": decision.get("approver")},
            )
        return {"plans": plans, "decision": verdict, "_summary": f"{verdict} by {decision.get('approver') or 'system'}"}

    # ------------------------------------------------------------ execute (MCP; bounded retry; idempotent)
    @step("execute_remediation")
    async def execute_remediation(state: NexusState) -> dict:
        plans = [dict(p) for p in state["plans"]]
        p = plans[state["plan_index"]]
        args: dict[str, Any] = {
            "organization_id": state["organization_id"],
            "device_id": state["device_id"],
            "plan_id": p["plan_id"],
            "approval_id": state["approval_id"],
            "idempotency_key": f"{p['plan_id']}:{state['approval_id']}",
            **p["params"],
        }
        results = list(state.get("execution_results") or [])
        errors = list(state.get("errors") or [])
        out, err = None, None
        for attempt in range(2):  # one bounded retry for operational failures, never for refusals
            try:
                out = await deps.devices.call(
                    p["action_id"], args, run_id=state["run_id"], ticket_id=state["ticket_id"], approval_id=state["approval_id"]
                )
                break
            except DeviceToolError as e:
                err = e
                if e.denied or e.offline or attempt == 1:
                    break
        async with session_scope() as s:
            if out is not None:
                p["status"] = "executed"
                results.append(
                    {
                        "plan_id": p["plan_id"],
                        "action_id": p["action_id"],
                        "ok": True,
                        "note": out.get("note"),
                        "replayed": out.get("replayed", False),
                        "simulated": True,
                    }
                )
                await audit.record(
                    s,
                    state["ticket_id"],
                    "tool_executed",
                    f"tool:{p['action_id']}",
                    {"plan_id": p["plan_id"], "note": out.get("note")},
                    run_id=state["run_id"],
                )
                await _emit(
                    s,
                    state,
                    "remediation.executed",
                    {"plan_id": p["plan_id"], "action_id": p["action_id"], "note": out.get("note"), "simulated": True},
                )
            else:
                assert err is not None
                p["status"] = "failed"
                rp = await s.get(RemediationPlan, _u(p["plan_id"]))
                if rp and rp.status != "failed":
                    rp.status = "failed"
                results.append({"plan_id": p["plan_id"], "action_id": p["action_id"], "ok": False, "error": err.message})
                errors.append(f"{p['action_id']}: {err.message}")
                await _emit(
                    s, state, "remediation.failed", {"plan_id": p["plan_id"], "action_id": p["action_id"], "error": err.message, "denied": err.denied}
                )
        return {
            "plans": plans,
            "execution_results": results,
            "errors": errors,
            "_summary": f"{p['action_id']} → " + (out.get("note", "done") if out else f"failed: {err.message if err else ''}"),
        }

    @step("verify_remediation")
    async def verify_remediation(state: NexusState) -> dict:
        plans = [dict(p) for p in state["plans"]]
        p = plans[state["plan_index"]]
        root = dict(state["root_cause"])
        try:
            v = await deps.devices.call(
                "verify_remediation",
                {
                    "organization_id": state["organization_id"],
                    "device_id": state["device_id"],
                    "plan_id": p["plan_id"],
                    "incident_id": state["incident_id"],
                },
                run_id=state["run_id"],
                ticket_id=state["ticket_id"],
            )
        except DeviceToolError as e:
            v = {"success": False, "checks": [], "error": e.message}
        p["status"] = "verified" if v["success"] else "unverified"
        if v["success"]:
            root["issues"] = [
                {**i, "status": "resolved", "resolved_by": "agent"}
                if i["issue_code"] == p["issue_code"] and all(i["params"].get(k) == val for k, val in p["params"].items())
                else i
                for i in root["issues"]
            ]
        results = [*(state.get("verification_results") or []), {"plan_id": p["plan_id"], **v}]
        async with session_scope() as s:
            inc = await s.get(Incident, _u(state["incident_id"]))
            if inc:
                inc.root_cause = root
            await _emit(
                s,
                state,
                "verification.completed",
                {
                    "plan_id": p["plan_id"],
                    "success": v["success"],
                    "checks": [{k: c[k] for k in ("check", "expected", "actual", "passed")} for c in v.get("checks", [])],
                },
            )
        return {
            "plans": plans,
            "root_cause": root,
            "verification_results": results,
            "_summary": ("verified: " if v["success"] else "NOT verified: ") + ", ".join(f"{c['check']}={c['actual']}" for c in v.get("checks", [])),
        }

    async def next_plan(state: NexusState) -> dict:
        return {"plan_index": state["plan_index"] + 1}

    # ------------------------------------------------------------ outcome
    @step("decide_outcome")
    async def decide_outcome(state: NexusState) -> dict:
        if state.get("device_offline"):
            return {"resolution_status": "escalated", "current_stage": "escalation", "_summary": "device offline: escalate"}
        issues = (state.get("root_cause") or {}).get("issues", [])
        if not issues:
            return {"resolution_status": "insufficient_evidence", "current_stage": "escalation", "_summary": "no grounded root cause: escalate"}
        open_ = [i for i in issues if i["status"] != "resolved"]
        if not open_:
            async with session_scope() as s:
                inc = await s.get(Incident, _u(state["incident_id"]))
                if inc:
                    await incident_svc.set_status(
                        s, inc, "resolved", run_id=state["run_id"], resolution="autonomous", note="All issues fixed by the agent and verified"
                    )
                    await _emit(s, state, "incident.resolved", {"by": "agent", "verified": True})
            return {"resolution_status": "resolved", "_summary": f"all {len(issues)} issue(s) fixed and verified"}
        return {
            "resolution_status": "escalated",
            "current_stage": "escalation",
            "_summary": f"{len(open_)} of {len(issues)} issue(s) still open: escalate",
        }

    @step("escalate_incident")
    async def escalate_incident(state: NexusState) -> dict:
        issues = [i for i in (state.get("root_cause") or {}).get("issues", []) if i["status"] != "resolved"]
        primary = issues[0] if issues else None
        required = list(ISSUE_SKILLS.get(primary["issue_code"], ("desktop_support",))) if primary else ["desktop_support"]
        reason = (
            "device offline during diagnosis"
            if state.get("device_offline")
            else f"unresolved: {', '.join(i['issue_code'] for i in issues)}"
            if issues
            else "no grounded root cause found"
        )
        engineer = None
        async with session_scope() as s:
            inc = await s.get(Incident, _u(state["incident_id"]), with_for_update=True)
            assert inc is not None
            rc = dict(inc.root_cause or {"issues": []})
            rc["issues"] = [{**i, "status": "escalated"} if i.get("status") != "resolved" else i for i in rc.get("issues", [])]
            inc.root_cause = rc
            await incident_svc.set_status(s, inc, "escalated", run_id=state["run_id"], note=reason, required_skills=required)
            await _emit(
                s,
                state,
                "incident.escalated",
                {"reason": reason, "required_skills": required, "security": bool({i["issue_code"] for i in issues} & SECURITY_ISSUES)},
            )
            a = await assignment_svc.assign(s, inc, cfg.match_weights, accept_sla_minutes=cfg.accept_sla_minutes, why=reason)
            if a:
                emp = await s.get(Employee, a.employee_id)
                engineer = {
                    "id": str(a.employee_id),
                    "name": emp.name if emp else None,
                    "score": a.matching_score,
                    "reason": a.reason,
                    "simulated": bool(emp and emp.is_simulated),
                }
        return {
            "assigned_engineer_id": engineer["id"] if engineer else None,
            "root_cause": {**state.get("root_cause", {}), "escalation": {"required_skills": required, "reason": reason, "engineer": engineer}},
            "_summary": f"needs {', '.join(required)} → "
            + (f"{engineer['name']} (score {engineer['score']})" if engineer else "no eligible engineer yet"),
        }

    # ------------------------------------------------------------ communication (approved templates + grounded explanation)
    @step("communicate")
    async def communicate(state: NexusState) -> dict:
        status = state.get("resolution_status")
        rc = state.get("root_cause") or {}
        dev = (state.get("device") or {}).get("hostname", "your device")
        fixed = [p for p in state.get("plans", []) if p["status"] == "verified"]
        if status == "needs_device":
            text = "Which device is this about? Please pick one of your registered devices and send your message again."
        elif status == "out_of_scope":
            text = (
                "I can help with IT problems on your work devices and applications. "
                "This request is outside what I can do, so I haven't taken any action."
            )
        else:
            parts = [rc.get("employee_explanation") or ""]
            if fixed:
                parts.append("I fixed and verified: " + "; ".join(p["title"] for p in fixed) + f" on {dev}.")
            if status == "resolved":
                parts.append("Everything I found is fixed and the checks pass now. Reply here if the problem comes back.")
            elif state.get("device_offline"):
                parts.append(f"I couldn't reach {dev}, so I've handed this to an IT engineer.")
            else:
                esc = rc.get("escalation") or {}
                eng = esc.get("engineer")
                blocked = [p for p in state.get("plans", []) if p["status"] in ("blocked", "rejected", "expired", "failed", "unverified")]
                if blocked:
                    parts.append("Not fixed automatically: " + "; ".join(f"{p['title']} ({p['status']})" for p in blocked) + ".")
                parts.append(
                    f"I've created an incident and assigned it to {eng['name']}{' (simulated engineer)' if eng.get('simulated') else ''}, "
                    f"who has the right skills ({', '.join(esc.get('required_skills', []))})."
                    if eng
                    else "I've created an incident for the IT team; no qualified engineer is free right now, so it is queued."
                )
            text = " ".join(x for x in parts if x).strip()
        async with session_scope() as s:
            await _say(s, state, text, {"kind": "summary", "resolution_status": status, "incident_id": state.get("incident_id")})
        return {"reply": text, "_summary": text[:120]}

    @step("finalize")
    async def finalize(state: NexusState) -> dict:
        status = state.get("resolution_status") or "escalated"
        run_status = {
            "resolved": "completed",
            "escalated": "escalated",
            "insufficient_evidence": "escalated",
            "out_of_scope": "out_of_scope",
            "needs_device": "needs_input",
        }.get(status, "completed")
        async with session_scope() as s:
            run = await s.get(AgentRun, state["run_id"])
            if run:
                run.status, run.current_node = run_status, None
            conv = await s.get(Conversation, _u(state.get("session_id"))) if state.get("session_id") else None
            if conv:
                conv.status = {"resolved": "resolved", "out_of_scope": "open", "needs_device": "open"}.get(status, "escalated")
            inc = await s.get(Incident, _u(state["incident_id"]))
            if inc and status in ("out_of_scope", "needs_device"):
                await incident_svc.set_status(s, inc, "closed", run_id=state["run_id"], note=status.replace("_", " "))
            await audit.record(s, state["ticket_id"], "run_finished", "agent", {"status": run_status, "resolution": status}, run_id=state["run_id"])
            await _emit(s, state, "workflow.completed", {"resolution_status": status, "run_status": run_status})
        return {"resolution_status": status, "_summary": status.replace("_", " ")}

    # ------------------------------------------------------------ wiring
    g = StateGraph(NexusState)
    for fn in (
        identify,
        triage,
        plan_investigation,
        run_diagnostics,
        retrieve_knowledge,
        determine_root_cause,
        plan_remediation,
        authorize,
        human_approval,
        execute_remediation,
        verify_remediation,
        decide_outcome,
        escalate_incident,
        communicate,
        finalize,
    ):
        g.add_node(fn.__name__, fn)
    g.add_node("next_plan", next_plan)

    g.add_edge(START, "identify")
    g.add_conditional_edges("identify", lambda s: "communicate" if s.get("resolution_status") == "needs_device" else "triage")
    g.add_conditional_edges("triage", lambda s: "communicate" if s.get("resolution_status") == "out_of_scope" else "plan_investigation")
    g.add_edge("plan_investigation", "run_diagnostics")
    g.add_conditional_edges("run_diagnostics", lambda s: "decide_outcome" if s.get("device_offline") else "retrieve_knowledge")
    g.add_edge("retrieve_knowledge", "determine_root_cause")
    g.add_edge("determine_root_cause", "plan_remediation")

    def pick(s: NexusState) -> str:
        plans = s.get("plans") or []
        return "authorize" if s.get("plan_index", 0) < len(plans) else "decide_outcome"

    g.add_conditional_edges("plan_remediation", pick, ["authorize", "decide_outcome"])
    g.add_conditional_edges("authorize", lambda s: {"blocked": "next_plan", "auto": "execute_remediation"}.get(s["policy_outcome"], "human_approval"))
    g.add_conditional_edges("human_approval", lambda s: "execute_remediation" if s.get("decision") == "approve" else "next_plan")
    g.add_conditional_edges(
        "execute_remediation", lambda s: "verify_remediation" if s["plans"][s["plan_index"]]["status"] == "executed" else "next_plan"
    )
    g.add_edge("verify_remediation", "next_plan")
    g.add_conditional_edges("next_plan", pick, ["authorize", "decide_outcome"])
    g.add_conditional_edges("decide_outcome", lambda s: "communicate" if s.get("resolution_status") == "resolved" else "escalate_incident")
    g.add_edge("escalate_incident", "communicate")
    g.add_edge("communicate", "finalize")
    g.add_edge("finalize", END)
    return g


__all__ = ["NODES", "TERMINAL", "NexusDeps", "NexusState", "build_nexus_graph", "CATALOG"]
