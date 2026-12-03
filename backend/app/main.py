"""FastAPI entrypoint. `create_app(overrides)` lets tests inject a fake LLM, in-memory Qdrant, in-process MCP and
an in-memory checkpointer; production wiring happens in the lifespan."""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from qdrant_client import AsyncQdrantClient
from sqlalchemy import text

from .agents.nexus.graph import NODES as NEXUS_NODES
from .agents.nexus.graph import NexusDeps
from .agents.nexus.runner import NexusRunner
from .agents.runner import RunManager
from .agents.state import NODES, AgentDeps
from .api import conversations, devices, incidents, operations, people, remediations, runs, tickets, workforce
from .config import Settings, get_settings
from .db.session import dispose, get_engine, init_engine
from .services import nexus_seed, sweeper
from .shared.api import create_app as base_app
from .shared.embeddings import FastEmbedder, HashEmbedder
from .shared.llm import LLMClient, client_from_settings
from .shared.logging import get_logger
from .tools.device_tools import DeviceTools
from .tools.knowledge_search import KnowledgeBase, load_kb
from .tools.ticket_actions import TicketActions

log = get_logger("main")


@dataclass
class Overrides:
    llm: LLMClient | None = None
    qdrant: AsyncQdrantClient | None = None
    embedder: Any = None
    mcp_target: Any = None
    checkpointer: Any = None
    init_db: bool = True
    background: bool = True          # housekeeping + simulator loops (tests drive them directly)


def create_app(settings: Settings | None = None, overrides: Overrides | None = None) -> FastAPI:
    s = settings or get_settings()
    o = overrides or Overrides()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with AsyncExitStack() as stack:
            if o.init_db:
                init_engine(s.database_url.get_secret_value())
            embedder = o.embedder or (HashEmbedder() if s.embedder == "hash" else FastEmbedder())
            qdrant = o.qdrant or AsyncQdrantClient(url=s.qdrant_url, timeout=10)
            kb = KnowledgeBase(qdrant, embedder, s.kb_collection)
            try:
                await kb.ingest(load_kb(s.kb_dir))
            except Exception as e:   # keep serving: retrieval failures surface per run as a recoverable state
                log.warning("kb_ingest_failed", error_type=type(e).__name__)
            checkpointer = o.checkpointer
            if checkpointer is None:
                from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
                pg = s.database_url.get_secret_value().replace("postgresql+psycopg://", "postgresql://")
                checkpointer = await stack.enter_async_context(AsyncPostgresSaver.from_conn_string(pg))
                await checkpointer.setup()
            deps = AgentDeps(llm=o.llm or client_from_settings(s), kb=kb,
                             actions=TicketActions(o.mcp_target or s.mcp_url, s.mcp_timeout_s), settings=s)
            rm = RunManager(deps, checkpointer)
            device_tools = DeviceTools(o.mcp_target or s.mcp_url, s.mcp_timeout_s)
            nexus = NexusRunner(NexusDeps(llm=deps.llm, kb=kb, devices=device_tools, settings=s), checkpointer)
            recovered = await rm.recover_interrupted()          # covers both kinds of run (one agent_runs table)
            if recovered:
                log.info("runs_recovered", count=recovered)
            if s.nexus_demo_seed:
                from .db.session import session_scope
                async with session_scope() as sess:
                    if await nexus_seed.seed(sess):
                        log.info("nexus_demo_seeded")
            app.state.runner, app.state.kb, app.state.settings = rm, kb, s
            app.state.nexus, app.state.devices = nexus, device_tools
            tasks = ([asyncio.create_task(sweeper.housekeeping_loop(nexus, s)), asyncio.create_task(sweeper.simulator_loop(device_tools, s))]
                     if o.background else [])
            yield
            for t in tasks:
                t.cancel()
            await rm.wait_idle(timeout_s=10)
            await nexus.wait_idle(timeout_s=10)
            if o.init_db:
                await dispose()

    app = base_app(s, title="NEXUS AI: Autonomous IT Support Operations", version="0.2.0",
                   description="Ticket triage and the NEXUS IT workflow (device diagnostics, policy-gated remediation, verification, "
                               "skill-based escalation). Write endpoints need X-API-Key; NEXUS endpoints act as the employee in X-Employee-Id.")
    app.router.lifespan_context = lifespan
    app.state.settings = s
    app.include_router(tickets.router)
    app.include_router(runs.router)
    for r in (people.router, devices.router, conversations.router, incidents.router, remediations.router, workforce.router, operations.router):
        app.include_router(r)

    @app.get("/api/v1/health", tags=["meta"])
    async def health():
        checks: dict[str, Any] = {}
        try:
            async with get_engine().connect() as c:
                await c.execute(text("select 1"))
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "down"
        try:
            checks["kb_chunks"] = await app.state.kb.count()
            checks["vector_store"] = "ok"
        except Exception:
            checks["vector_store"] = "down"
        return {"ok": checks.get("database") == "ok", "model": s.llm_model, "tracing": s.tracing_enabled, **checks}

    @app.get("/api/v1/meta", tags=["meta"])
    async def meta():
        return {"workflow": [{"id": n, "label": label} for n, label in NODES], "model": s.llm_model,
                "nexus_workflow": [{"id": n, "label": label, "agent": a} for n, label, a in NEXUS_NODES],
                "host_probe": bool(s.host_probe_url), "write_protected": s.api_key is not None}

    return app


app = create_app()
