"""Test harness: real Postgres (support_test DB), real in-memory Qdrant, the real MCP server in-process, an in-memory
LangGraph checkpointer and a scripted fake LLM. No test needs a running model or network services besides Postgres."""
from __future__ import annotations

import json
import os
import re
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import SecretStr
from qdrant_client import AsyncQdrantClient
from sqlalchemy import text

from app.config import Settings
from app.db import session as dbs
from app.db.models import Base
from app.main import Overrides, create_app
from app.mcp_server.server import mcp
from app.shared.embeddings import HashEmbedder
from app.shared.llm import FakeLLM, LLMError

TEST_DB = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://support_app:support-dev@postgres:5432/support_test")
KB_DIR = Path(os.getenv("KB_DIR", Path(__file__).resolve().parents[2] / "data" / "knowledge_base"))
API_KEY = "test-key"
H = {"x-api-key": API_KEY}


def chunk_ids(messages: list[dict]) -> list[str]:
    return re.findall(r"chunk_id: (\S+)", " ".join(m["content"] for m in messages))


def ticket_text(messages: list[dict]) -> str:
    return " ".join(m["content"] for m in messages if m["role"] == "user").lower()


class Script:
    """Deterministic stand-in for the model. Markers in the ticket body steer the scenario:
    [close] / [none] -> proposed action; [badcite] -> invalid citations; [critical] -> critical urgency."""

    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, messages: list[dict], schema: type) -> dict:
        self.calls.append(schema.__name__)
        t = ticket_text(messages)
        if schema.__name__ in ("Triage", "RootCause"):
            return nexus_script(schema.__name__, messages, t)
        if schema.__name__ == "TicketClassification":
            cat = ("outage" if "down" in t or "503" in t else "security" if "hacked" in t else "billing" if "charge" in t
                   else "login" if "password" in t else "bug")
            return {"category": cat, "urgency": "critical" if "[critical]" in t else "medium", "severity": "sev3",
                    "confidence": 0.8, "reason": "test"}
        ids = chunk_ids(messages)
        if schema.__name__ == "Investigation":
            return {"summary": "Customer issue matches the article.", "likely_cause": "known cause", "evidence_ids": ids[:2],
                    "confidence": 0.7}
        action = "close_ticket" if "[close]" in t else "none" if "[none]" in t else "send_customer_reply"
        cited = ["made-up#chunk"] if "[badcite]" in t else ids[:1]
        return {"customer_reply": "Please follow the steps in our guide.", "internal_steps": ["check guide"],
                "proposed_action": action, "action_reason": "evidence covers it", "cited_chunk_ids": cited}


def nexus_script(name: str, messages: list[dict], t: str) -> dict:
    """NEXUS stand-in. Markers: [triage-fail] / [rc-fail] -> model error; [badrc] -> an ungrounded issue (must be dropped);
    [silent-rc] -> the model returns no issues (rules must still account for the findings)."""
    msg = t.split("new message:")[-1] if "new message:" in t else t
    if name == "Triage":
        if "[triage-fail]" in msg:
            raise LLMError("model timed out")
        cat = ("security" if any(w in msg for w in ("virus", "hacked", "miner")) else
               "performance" if any(w in msg for w in ("slow", "freez")) else "vpn" if "vpn" in msg else
               "storage" if any(w in msg for w in ("disk", "space")) else "os_service" if "print" in msg else
               "network" if any(w in msg for w in ("website", "dns", "internet")) else "application")
        sec = ["vpn"] if "vpn" in msg and cat != "vpn" else []
        return {"category": cat, "secondary_categories": sec, "severity": "sev2", "urgency": "high", "symptoms": [msg[:40]],
                "summary": msg.strip()[:150] or "issue", "in_scope": "flight" not in msg, "confidence": 0.8}
    if "[rc-fail]" in t:
        raise LLMError("model timed out")
    user = next(m["content"] for m in messages if m["role"] == "user")
    block = user.split("Findings (trusted, measured):\n", 1)[1].split("\n\nKnowledge:", 1)[0]
    findings = json.loads(block)
    chunks = chunk_ids(messages)
    issues = [] if "[silent-rc]" in t else [
        {"issue_code": f["can_indicate"][0], "finding_ids": [f["id"]], "chunk_ids": chunks[:1], "explanation": f["summary"], "confidence": 0.8}
        for f in findings if f["can_indicate"] and f["severity"] != "info"]
    if "[badrc]" in t:
        issues.append({"issue_code": "malware_suspected", "finding_ids": ["made.up"], "chunk_ids": ["nope#x"], "explanation": "invented",
                       "confidence": 0.99})
    return {"issues": issues, "summary": "test root cause", "employee_explanation": "We found what is slowing you down."}


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(database_url=SecretStr(TEST_DB), api_key=SecretStr(API_KEY), embedder="hash", kb_dir=KB_DIR,
                    retrieval_min_score=0.05, rate_limit_per_minute=10_000, log_json=False, mcp_timeout_s=10,
                    langfuse_host=None, nexus_demo_seed=False, nexus_min_score=0.05, host_probe_url=None, host_probe_token=None)


@pytest.fixture(scope="session", autouse=True)
def no_host_probe():
    """The in-process MCP server reads process settings; tests must not depend on a probe running on the developer's machine."""
    from app.device_gateway.adapters import Registry
    from app.mcp_server.device_tools import set_registry

    set_registry(Registry())
    yield
    set_registry(None)


@pytest.fixture(scope="session", autouse=True)
async def schema(settings):
    eng = dbs.init_engine(settings.database_url.get_secret_value(), pool_size=5)
    async with eng.begin() as c:
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
    yield
    await dbs.dispose()


@pytest.fixture(autouse=True)
async def clean_db(schema):
    async with dbs.get_engine().begin() as c:
        await c.execute(text("TRUNCATE nexus_events, technician_tasks, engineer_assignments, device_verifications, remediation_executions, "
                             "remediation_plans, diagnostic_reports, chat_messages, conversations, incidents, device_diagnostics, device_metrics, "
                             "devices, employee_skills, skills, employees, organizations, "
                             "outbox_messages, tool_calls, approvals, run_events, ticket_events, agent_runs, tickets RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def script() -> Script:
    return Script()


@pytest.fixture
def checkpointer():
    return InMemorySaver()


@pytest.fixture
async def qdrant() -> AsyncIterator[AsyncQdrantClient]:
    c = AsyncQdrantClient(location=":memory:")
    yield c
    await c.close()


@pytest.fixture
async def app(settings, script, checkpointer, qdrant):
    a = create_app(settings, Overrides(llm=FakeLLM(script), qdrant=qdrant, embedder=HashEmbedder(), mcp_target=mcp,
                                      checkpointer=checkpointer, init_db=False, background=False))
    async with a.router.lifespan_context(a):
        yield a


@pytest.fixture
async def client(app) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def make_ticket(client, subject="Charged twice", body="My card was charged twice this month for the Pro plan.", **kw):
    r = await client.post("/api/v1/tickets", json={"subject": subject, "body": body, "customer_email": "a@b.example", **kw}, headers=H)
    assert r.status_code == 201, r.text
    return r.json()


async def run_to_rest(client, app, ticket_id: int) -> dict:
    """Start a run and wait until it settles (waiting_approval or a terminal state)."""
    r = await client.post(f"/api/v1/tickets/{ticket_id}/runs", headers=H)
    assert r.status_code == 202, r.text
    await app.state.runner.wait_idle()
    return (await client.get(f"/api/v1/runs/{r.json()['run_id']}")).json()


async def decide(client, app, approval_id: int, decision: str = "approve", approver: str = "dana ops"):
    r = await client.post(f"/api/v1/approvals/{approval_id}/decision", json={"decision": decision, "approver": approver}, headers=H)
    await app.state.runner.wait_idle()
    return r


# ---------------------------------------------------------------- NEXUS helpers
@pytest.fixture
async def org(app) -> dict:
    """The synthetic demo organizations; returns ids by first name plus helpers' lookups."""
    from sqlalchemy import select

    from app.db.nexus_models import Device, Employee
    from app.services.nexus_seed import seed
    async with dbs.session_scope() as s:
        await seed(s)
        people = {e.name.split()[0].lower(): str(e.id) for e in (await s.execute(select(Employee))).scalars()}
        devices = {d.hostname: str(d.id) for d in (await s.execute(select(Device))).scalars()}
    return {**people, "devices": devices}


def who(employee_id: str) -> dict:
    return {**H, "x-employee-id": employee_id}


async def chat(client, app, employee_id: str, device_id: str | None, text: str) -> dict:
    """Start a conversation with a first message and wait until the workflow rests. Returns the conversation."""
    r = await client.post("/api/v1/conversations", json={"device_id": device_id, "message": text}, headers=who(employee_id))
    assert r.status_code == 201, r.text
    await app.state.nexus.wait_idle(30)
    return (await client.get(f"/api/v1/conversations/{r.json()['id']}", headers=who(employee_id))).json()


async def run_of(client, conv: dict, employee_id: str) -> dict:
    return (await client.get(f"/api/v1/runs/{conv['run_id']}", headers=who(employee_id))).json()
