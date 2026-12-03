"""Test harness: real Postgres (support_test DB), real in-memory Qdrant, the real MCP server in-process, an in-memory
LangGraph checkpointer and a scripted fake LLM. No test needs a running model or network services besides Postgres."""
from __future__ import annotations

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
from app.shared.llm import FakeLLM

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


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(database_url=SecretStr(TEST_DB), api_key=SecretStr(API_KEY), embedder="hash", kb_dir=KB_DIR,
                    retrieval_min_score=0.05, rate_limit_per_minute=10_000, log_json=False, mcp_timeout_s=10,
                    langfuse_host=None)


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
        await c.execute(text("TRUNCATE outbox_messages, tool_calls, approvals, run_events, ticket_events, agent_runs, tickets "
                             "RESTART IDENTITY CASCADE"))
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
                                      checkpointer=checkpointer, init_db=False))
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
