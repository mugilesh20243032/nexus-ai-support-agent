"""Runs the support graph in background tasks with a durable checkpointer.

start()  -> new run for a ticket
resume() -> continue after a human approval decision (Command(resume=...))
retry()  -> re-run from the last checkpoint after a failure (the failed node runs again)
"""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from sqlalchemy import select, update

from ..db.models import AgentRun, Ticket
from ..db.session import session_scope
from ..services import audit
from ..shared.errors import AppError, Conflict, NotFound
from ..shared.logging import get_logger
from ..shared.tracing import flush, graph_callbacks, run_span
from .graph import build_graph, safe_error

log = get_logger("runner")


class RunManager:
    run_name = "support_run"

    def __init__(self, deps: Any, checkpointer: Any, graph: Any = None):
        self.deps = deps
        self.graph = graph.compile(checkpointer=checkpointer) if graph is not None else build_graph(deps).compile(checkpointer=checkpointer)
        self._tasks: set[asyncio.Task] = set()
        self._locks: dict[str, asyncio.Lock] = {}

    # ---------------------------------------------------------------- public API
    async def start(self, ticket_id: int) -> str:
        async with session_scope() as s:
            t = await s.get(Ticket, ticket_id, with_for_update=True)
            if t is None:
                raise NotFound("Ticket", ticket_id)
            if t.status in ("closed", "resolved"):
                raise Conflict(f"Ticket {ticket_id} is {t.status}; reopen it before running the agent")
            active = (await s.execute(select(AgentRun.id).where(AgentRun.ticket_id == ticket_id,
                                                                AgentRun.status.in_(("queued", "running", "waiting_approval"))))).first()
            if active:
                raise Conflict(f"Ticket {ticket_id} already has an active run", {"run_id": active[0]})
            run_id = str(uuid.uuid4())
            s.add(AgentRun(id=run_id, ticket_id=ticket_id, status="queued", model=self.deps.llm.model))
            t.status = "in_progress"
            await s.flush()
            await audit.record(s, ticket_id, "run_started", "agent", {"run_id": run_id}, run_id=run_id)
            ticket = {"subject": t.subject, "body": t.body, "channel": t.channel}
        self._spawn(run_id, {"run_id": run_id, "ticket_id": ticket_id, "ticket": ticket})
        return run_id

    async def resume(self, run_id: str, decision: dict) -> None:
        async with session_scope() as s:
            run = await s.get(AgentRun, run_id)
            if run is None:
                raise NotFound("Run", run_id)
            if run.status != "waiting_approval":
                raise Conflict(f"Run {run_id} is {run.status}, not waiting for approval")
            run.status = "running"
        self._spawn(run_id, Command(resume=decision))

    async def retry(self, run_id: str) -> None:
        async with session_scope() as s:
            run = await s.get(AgentRun, run_id)
            if run is None:
                raise NotFound("Run", run_id)
            if run.status != "failed":
                raise Conflict(f"Only failed runs can be retried (run is {run.status})")
            run.status, run.error = "running", None
            await audit.run_event(s, run_id, "status", None, "running", summary="Retrying from the last checkpoint")
            await audit.record(s, run.ticket_id, "run_retried", "user", {}, run_id=run_id)
        self._spawn(run_id, None)

    async def after_failure(self, run_id: str, message: str) -> None:
        """Hook for subclasses (the NEXUS runner updates its incident and conversation)."""

    async def wait_idle(self, timeout_s: float = 30) -> None:
        """Tests/eval: wait until every background run task has settled."""
        if self._tasks:
            await asyncio.wait_for(asyncio.gather(*list(self._tasks), return_exceptions=True), timeout_s)

    async def recover_interrupted(self) -> int:
        """On startup: runs left 'running'/'queued' by a crash or restart become failed + retryable."""
        async with session_scope() as s:
            res = await s.execute(update(AgentRun).where(AgentRun.status.in_(("running", "queued")))
                                  .values(status="failed", error="Interrupted by a server restart. Retry to continue from the last checkpoint.")
                                  .returning(AgentRun.id))
            ids = [r[0] for r in res]
            for rid in ids:
                await audit.run_event(s, rid, "status", None, "failed", error="Interrupted by a server restart")
        return len(ids)

    # ---------------------------------------------------------------- internals
    def _spawn(self, run_id: str, inp: Any) -> None:
        task = asyncio.create_task(self._drive(run_id, inp), name=f"run-{run_id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _drive(self, run_id: str, inp: Any) -> None:
        lock = self._locks.setdefault(run_id, asyncio.Lock())
        async with lock:
            with run_span(self.run_name, input={"run_id": run_id}, metadata={"run_id": run_id}) as (trace_id, _url):
                if trace_id:
                    async with session_scope() as s:
                        run = await s.get(AgentRun, run_id)
                        if run and not run.trace_id:
                            run.trace_id = trace_id
                config: RunnableConfig = {"configurable": {"thread_id": run_id}, "callbacks": graph_callbacks(), "run_name": self.run_name,
                          "metadata": {"run_id": run_id}}
                try:
                    await self.graph.ainvoke(inp, config)
                except Exception as e:
                    msg = safe_error(e)
                    log.warning("run_failed", run_id=run_id, error_type=type(e).__name__, code=getattr(e, "code", None))
                    async with session_scope() as s:
                        run = await s.get(AgentRun, run_id)
                        if run:
                            run.status, run.error = "failed", msg
                            await audit.record(s, run.ticket_id, "run_failed", "agent",
                                               {"error": msg, "node": run.current_node, "retryable": not isinstance(e, AppError) or
                                                e.code not in ("tool_denied",)}, run_id=run_id)
                        await audit.run_event(s, run_id, "status", None, "failed", error=msg)
                    await self.after_failure(run_id, msg)
                finally:
                    flush()
