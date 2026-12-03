"""Runs the NEXUS graph. Reuses the original RunManager (background tasks, per-run locks, Postgres checkpoints, resume, retry,
restart recovery); runs are rows in agent_runs with kind='nexus' and belong to the incident's ticket."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from ...db.models import AgentRun
from ...db.nexus_models import ChatMessage, Conversation, Employee, Incident
from ...db.session import session_scope
from ...services import audit, events
from ...services import incidents as incident_svc
from ...shared.errors import Conflict, NotFound
from ..runner import RunManager
from .graph import NexusDeps, build_nexus_graph

ACTIVE = ("queued", "running", "waiting_approval")
OPEN_INCIDENT = ("open", "diagnosing", "awaiting_approval", "remediating")


class NexusRunner(RunManager):
    run_name = "nexus_run"

    def __init__(self, deps: NexusDeps, checkpointer: Any):
        super().__init__(deps, checkpointer, graph=build_nexus_graph(deps))

    async def active_run(self, conversation_id: uuid.UUID) -> AgentRun | None:
        async with session_scope() as s:
            conv = await s.get(Conversation, conversation_id)
            if conv is None or conv.incident_id is None:
                return None
            inc = await s.get(Incident, conv.incident_id)
            if inc is None or not inc.run_id:
                return None
            run = await s.get(AgentRun, inc.run_id)
            return run if run and run.status in ACTIVE else None

    async def start_for_message(self, conversation_id: uuid.UUID, message: str, device_id: uuid.UUID | None = None) -> str:
        """A new employee message starts a workflow run unless one is already active or an engineer owns the incident."""
        async with session_scope() as s:
            conv = await s.get(Conversation, conversation_id, with_for_update=True)
            if conv is None:
                raise NotFound("Conversation", conversation_id)
            emp = await s.get(Employee, conv.employee_id)
            assert emp is not None
            if device_id:
                conv.device_id = device_id
            inc = await s.get(Incident, conv.incident_id) if conv.incident_id else None
            if inc and inc.run_id:
                run = await s.get(AgentRun, inc.run_id)
                if run and run.status in ACTIVE:
                    raise Conflict("The assistant is still working on your last message", {"run_id": run.id})
            if inc is None or inc.status in ("resolved", "closed", "failed"):
                inc = await incident_svc.create_incident(
                    s,
                    organization_id=conv.organization_id,
                    employee=emp,
                    title=message[:120],
                    description=message,
                    device_id=conv.device_id,
                    conversation_id=conv.id,
                )
                conv.incident_id = inc.id
            elif inc.status not in OPEN_INCIDENT:
                raise Conflict("An engineer is already working on this incident", {"incident_id": str(inc.id), "status": inc.status})
            history = [
                {"sender": m.sender, "content": m.content}
                for m in (
                    await s.execute(select(ChatMessage).where(ChatMessage.conversation_id == conv.id).order_by(ChatMessage.id.desc()).limit(6))
                ).scalars()
            ][::-1]
            run_id = str(uuid.uuid4())
            s.add(AgentRun(id=run_id, kind="nexus", ticket_id=inc.ticket_id, status="queued", model=self.deps.llm.model))
            inc.run_id = run_id
            conv.status = "diagnosing"
            await s.flush()
            await audit.record(s, inc.ticket_id, "run_started", "agent", {"run_id": run_id, "kind": "nexus"}, run_id=run_id)  # type: ignore[arg-type]
            state = {
                "run_id": run_id,
                "session_id": str(conv.id),
                "organization_id": str(conv.organization_id),
                "employee_id": str(emp.id),
                "device_id": str(conv.device_id) if conv.device_id else None,
                "incident_id": str(inc.id),
                "ticket_id": inc.ticket_id,
                "message": message,
                "conversation": history[:-1],
                "plans": [],
                "plan_index": 0,
                "errors": [],
                "retry_count": 0,
            }
        self._spawn(run_id, state)
        return run_id

    async def after_failure(self, run_id: str, message: str) -> None:
        async with session_scope() as s:
            inc = (await s.execute(select(Incident).where(Incident.run_id == run_id))).scalar_one_or_none()
            if inc is None:
                return
            await events.emit(
                s,
                inc.organization_id,
                "workflow.failed",
                {"error": message, "retryable": True},
                incident_id=inc.id,
                conversation_id=inc.conversation_id,
                run_id=run_id,
            )
            if inc.conversation_id:
                s.add(
                    ChatMessage(
                        conversation_id=inc.conversation_id,
                        sender="system",
                        content=f"Something went wrong while I was working on this ({message}). IT can retry from the last completed step.",
                        meta={"kind": "failure", "run_id": run_id},
                    )
                )
                conv = await s.get(Conversation, inc.conversation_id)
                if conv:
                    conv.status = "failed"

    async def retry(self, run_id: str) -> None:
        await super().retry(run_id)
        async with session_scope() as s:
            inc = (await s.execute(select(Incident).where(Incident.run_id == run_id))).scalar_one_or_none()
            if inc:
                await events.emit(
                    s,
                    inc.organization_id,
                    "workflow.retried",
                    {"from": "last checkpoint"},
                    incident_id=inc.id,
                    conversation_id=inc.conversation_id,
                    run_id=run_id,
                )
                if inc.conversation_id:
                    conv = await s.get(Conversation, inc.conversation_id)
                    if conv:
                        conv.status = "diagnosing"
