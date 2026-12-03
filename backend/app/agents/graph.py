"""LangGraph support workflow.

classify -> retrieve -> (investigate -> draft | insufficient_evidence) -> apply_policy -> (human_approval) -> execute -> finalize

Each node is wrapped by `instrumented`, which persists node start/finish/failure events (streamed to the UI), merges the
node's public output into agent_runs.result, and turns exceptions into a visible, retryable failed state.
"""
from __future__ import annotations

import time
from functools import wraps

from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import select

from ..db.models import AgentRun, Approval, Ticket
from ..db.session import session_scope
from ..schemas.agent import Evidence, Investigation, ResolutionDraft, TicketClassification
from ..services import audit
from ..shared.errors import AppError
from ..shared.llm import LLMResult
from ..shared.logging import get_logger
from . import prompts
from .state import PUBLIC_KEYS, AgentDeps, SupportState

log = get_logger("agent")
SENSITIVE_ACTIONS = {"close_ticket", "send_customer_reply"}
TEAM_BY_CATEGORY = {"billing": "billing_ops", "security": "security", "outage": "engineering", "bug": "engineering"}


def safe_error(e: Exception) -> str:
    return e.message if isinstance(e, AppError) else f"Unexpected {type(e).__name__} while running this step."


async def add_usage(run_id: str, res: LLMResult) -> None:
    async with session_scope() as s:
        run = await s.get(AgentRun, run_id)
        if run:
            run.prompt_tokens += res.usage.prompt_tokens
            run.completion_tokens += res.usage.completion_tokens
            run.model = res.model


def instrumented(name: str):
    def deco(fn):
        @wraps(fn)
        async def wrapper(state: SupportState) -> dict:
            run_id = state["run_id"]
            async with session_scope() as s:
                run = await s.get(AgentRun, run_id)
                if run:
                    run.current_node, run.status = name, "running"
                await audit.run_event(s, run_id, "node", name, "running")
            t0 = time.perf_counter()
            try:
                out = await fn(state) or {}
            except GraphInterrupt:
                async with session_scope() as s:
                    await audit.run_event(s, run_id, "node", name, "waiting_approval",
                                          duration_ms=int((time.perf_counter() - t0) * 1000), summary="Waiting for a human decision")
                raise
            except Exception as e:
                async with session_scope() as s:
                    await audit.run_event(s, run_id, "node", name, "failed", duration_ms=int((time.perf_counter() - t0) * 1000),
                                          error=safe_error(e))
                raise
            summary = out.pop("_summary", None)
            async with session_scope() as s:
                run = await s.get(AgentRun, run_id)
                if run:
                    merged = dict(run.result or {})
                    merged.update({k: out[k] for k in PUBLIC_KEYS if k in out})
                    run.result = merged
                await audit.run_event(s, run_id, "node", name, "completed", duration_ms=int((time.perf_counter() - t0) * 1000),
                                      summary=summary)
            return out
        return wrapper
    return deco


def build_graph(deps: AgentDeps) -> StateGraph:
    cfg = deps.settings

    @instrumented("classify_ticket")
    async def classify_ticket(state: SupportState) -> dict:
        res = await deps.llm.complete_structured(prompts.classify_messages(state["ticket"]), TicketClassification,
                                                 name="classify_ticket")
        await add_usage(state["run_id"], res)
        c = res.output
        async with session_scope() as s:
            t = await s.get(Ticket, state["ticket_id"])
            if t:
                t.category, t.urgency, t.severity = c.category, c.urgency, c.severity
            await audit.record(s, state["ticket_id"], "classified", "agent", c.model_dump(), run_id=state["run_id"])
        return {"classification": c.model_dump(),
                "_summary": f"{c.category} · {c.urgency} urgency · {c.severity} ({c.confidence:.0%} confident)"}

    @instrumented("retrieve_knowledge")
    async def retrieve_knowledge(state: SupportState) -> dict:
        t = state["ticket"]
        ev = await deps.kb.search(f"{t['subject']}\n{t['body'][:1500]}", top_k=cfg.retrieval_top_k, min_score=cfg.retrieval_min_score,
                                  domain="support")
        status = "ok" if ev else "insufficient"
        return {"evidence": [e.model_dump() for e in ev], "retrieval_status": status,
                "_summary": f"{len(ev)} source(s): " + ", ".join(sorted({e.title for e in ev})) if ev
                else f"No knowledge-base evidence above the {cfg.retrieval_min_score} relevance threshold"}

    @instrumented("investigate_issue")
    async def investigate_issue(state: SupportState) -> dict:
        ev = [Evidence(**e) for e in state["evidence"]]
        res = await deps.llm.complete_structured(prompts.investigate_messages(state["ticket"], state["classification"], ev),
                                                 Investigation, name="investigate_issue")
        await add_usage(state["run_id"], res)
        inv = res.output
        allowed = {e.chunk_id for e in ev}
        inv.evidence_ids = [i for i in inv.evidence_ids if i in allowed]
        return {"investigation": inv.model_dump(), "_summary": f"{inv.likely_cause} ({inv.confidence:.0%})"}

    @instrumented("draft_resolution")
    async def draft_resolution(state: SupportState) -> dict:
        ev = [Evidence(**e) for e in state["evidence"]]
        allowed = {e.chunk_id for e in ev}
        feedback = None
        draft: ResolutionDraft | None = None
        for _attempt in range(2):   # one bounded retry when citations don't match the retrieved evidence
            res = await deps.llm.complete_structured(
                prompts.resolve_messages(state["ticket"], state["classification"], state.get("investigation"), ev, feedback),
                ResolutionDraft, name="draft_resolution")
            await add_usage(state["run_id"], res)
            draft = res.output
            bad = [c for c in draft.cited_chunk_ids if c not in allowed]
            if not bad and (draft.cited_chunk_ids or draft.proposed_action in ("escalate_ticket", "none")):
                break
            feedback = (f"Your citations {bad or '[]'} are not valid. Cite only these chunk_ids: {sorted(allowed)}. "
                        "If none support a reply, propose escalate_ticket.")
        assert draft is not None
        cited = [c for c in draft.cited_chunk_ids if c in allowed]
        grounded = bool(cited) or draft.proposed_action in ("escalate_ticket", "none")
        draft.cited_chunk_ids = cited
        return {"resolution": draft.model_dump(), "grounded": grounded,
                "_summary": f"Proposes {draft.proposed_action.replace('_', ' ')}; cites {len(cited)} source(s)"
                            + ("" if grounded else " (ungrounded)")}

    async def insufficient_evidence(state: SupportState) -> dict:
        c = state["classification"]
        reply = ("Thanks for reaching out. We're looking into this and a specialist will follow up with you shortly.")
        return {"resolution": ResolutionDraft(customer_reply=reply, internal_steps=["No matching troubleshooting article; route to a specialist."],
                                              proposed_action="escalate_ticket",
                                              action_reason="No knowledge-base evidence above the relevance threshold.",
                                              cited_chunk_ids=[]).model_dump(),
                "grounded": False, "investigation": None,
                "_summary": f"Escalating: no evidence for a {c['category']} ticket"}

    @instrumented("apply_policy")
    async def apply_policy(state: SupportState) -> dict:
        """Deterministic safety rules. The model proposes; this decides."""
        r = dict(state["resolution"])
        c = state["classification"]
        notes: list[str] = []
        action = r["proposed_action"]
        if c["category"] in cfg.escalate_categories and action != "escalate_ticket":
            notes.append(f"{c['category']} tickets are always escalated")
            action = "escalate_ticket"
        elif c["urgency"] == "critical" and action != "escalate_ticket":
            notes.append("critical urgency is always escalated")
            action = "escalate_ticket"
        elif not state.get("grounded", False) and action in SENSITIVE_ACTIONS:
            notes.append("draft was not grounded in retrieved evidence")
            action = "escalate_ticket"
        if action == "escalate_ticket":
            r["team"] = TEAM_BY_CATEGORY.get(c["category"], "tier2")
        r["proposed_action"] = action
        if notes:
            r["action_reason"] = f"Policy override: {'; '.join(notes)}. Model reason: {r['action_reason']}"[:300]
        return {"resolution": r, "policy_notes": notes,
                "_summary": f"{action.replace('_', ' ')}" + (f" (override: {'; '.join(notes)})" if notes else " (no override)")}

    @instrumented("human_approval")
    async def human_approval(state: SupportState) -> dict:
        r = state["resolution"]
        async with session_scope() as s:
            appr = (await s.execute(select(Approval).where(Approval.run_id == state["run_id"], Approval.action == r["proposed_action"])
                                    .order_by(Approval.id.desc()))).scalars().first()
            if appr is None:   # interrupt() re-runs this node on resume: create the request only once
                appr = Approval(run_id=state["run_id"], ticket_id=state["ticket_id"], action=r["proposed_action"],
                                payload={"customer_reply": r["customer_reply"], "internal_steps": r["internal_steps"],
                                         "action_reason": r["action_reason"], "cited_chunk_ids": r["cited_chunk_ids"]})
                s.add(appr)
                await s.flush()
                t = await s.get(Ticket, state["ticket_id"])
                if t:
                    t.status = "waiting_approval"
                run = await s.get(AgentRun, state["run_id"])
                if run:
                    run.status = "waiting_approval"
                await audit.record(s, state["ticket_id"], "approval_requested", "agent",
                                   {"approval_id": appr.id, "action": appr.action}, run_id=state["run_id"])
                await audit.run_event(s, state["run_id"], "approval", "human_approval", "waiting_approval",
                                      approval_id=appr.id, action=appr.action)
            approval_id = appr.id
        decision = interrupt({"approval_id": approval_id, "action": r["proposed_action"]})
        verdict = decision.get("decision") if isinstance(decision, dict) else None
        if verdict not in ("approve", "reject"):
            raise AppError("bad_decision", "Approval decision must be approve or reject", 400)
        return {"approval_id": approval_id, "decision": verdict,
                "_summary": f"{'Approved' if verdict == 'approve' else 'Rejected'} by {decision.get('approver', 'unknown')}"}

    @instrumented("execute_action")
    async def execute_action(state: SupportState) -> dict:
        r, tid, rid = state["resolution"], state["ticket_id"], state["run_id"]
        action = r["proposed_action"]
        if action == "escalate_ticket":
            res = await deps.actions.call(rid, tid, "escalate_ticket", {"ticket_id": tid, "team": r.get("team", "tier2"),
                                                                       "reason": r["action_reason"]})
        elif action == "close_ticket":
            res = await deps.actions.call(rid, tid, "close_ticket", {"ticket_id": tid, "approval_id": state["approval_id"],
                                                                    "resolution_note": "; ".join(r["internal_steps"])[:500]},
                                          approval_id=state["approval_id"])
        elif action == "send_customer_reply":
            res = await deps.actions.call(rid, tid, "send_customer_reply", {"ticket_id": tid, "approval_id": state["approval_id"]},
                                          approval_id=state["approval_id"])
        else:
            return {"action_result": None, "_summary": "No action"}
        return {"action_result": res, "_summary": f"{action.replace('_', ' ')} → {res.get('status', 'ok')}"}

    @instrumented("finalize")
    async def finalize(state: SupportState) -> dict:
        if state.get("decision") == "reject":
            final = "rejected"
        elif state.get("retrieval_status") == "insufficient":
            final = "insufficient_evidence"
        else:
            final = "completed"
        async with session_scope() as s:
            run = await s.get(AgentRun, state["run_id"])
            if run:
                run.status, run.current_node = final, None
            t = await s.get(Ticket, state["ticket_id"])
            if t and final == "rejected" and t.status == "waiting_approval":
                t.status = "open"     # a human said no: hand the ticket back to the queue
            await audit.record(s, state["ticket_id"], "run_finished", "agent", {"status": final}, run_id=state["run_id"])
        return {"final_status": final, "_summary": final.replace("_", " ")}

    # shown on the timeline in the "Investigate issue" slot, so the UI's fixed step list stays accurate on this branch
    insufficient_evidence = instrumented("investigate_issue")(insufficient_evidence)

    g = StateGraph(SupportState)
    g.add_node("classify_ticket", classify_ticket)
    g.add_node("retrieve_knowledge", retrieve_knowledge)
    g.add_node("investigate_issue", investigate_issue)
    g.add_node("insufficient_evidence", insufficient_evidence)
    g.add_node("draft_resolution", draft_resolution)
    g.add_node("apply_policy", apply_policy)
    g.add_node("human_approval", human_approval)
    g.add_node("execute_action", execute_action)
    g.add_node("finalize", finalize)

    g.add_edge(START, "classify_ticket")
    g.add_edge("classify_ticket", "retrieve_knowledge")
    g.add_conditional_edges("retrieve_knowledge", lambda s: "investigate_issue" if s["retrieval_status"] == "ok" else "insufficient_evidence",
                            {"investigate_issue": "investigate_issue", "insufficient_evidence": "insufficient_evidence"})
    g.add_edge("investigate_issue", "draft_resolution")
    g.add_edge("draft_resolution", "apply_policy")
    g.add_edge("insufficient_evidence", "apply_policy")

    def after_policy(s: SupportState) -> str:
        a = s["resolution"]["proposed_action"]
        return "human_approval" if a in SENSITIVE_ACTIONS else "execute_action" if a == "escalate_ticket" else "finalize"

    g.add_conditional_edges("apply_policy", after_policy,
                            {"human_approval": "human_approval", "execute_action": "execute_action", "finalize": "finalize"})
    g.add_conditional_edges("human_approval", lambda s: "execute_action" if s.get("decision") == "approve" else "finalize",
                            {"execute_action": "execute_action", "finalize": "finalize"})
    g.add_edge("execute_action", "finalize")
    g.add_edge("finalize", END)
    return g
