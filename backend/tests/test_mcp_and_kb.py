"""The MCP server is a security boundary of its own; the knowledge base must chunk, ingest and search correctly."""
import pytest
from mcp import Client

from app.db.models import AgentRun, Approval, Ticket
from app.db.session import session_scope
from app.mcp_server.server import mcp
from app.shared.embeddings import HashEmbedder
from app.tools.knowledge_search import KnowledgeBase, chunk_markdown, load_kb

from .conftest import KB_DIR


async def _setup(action="close_ticket", status="approved"):
    async with session_scope() as s:
        t = Ticket(subject="s", body="body text here", customer_email="c@d.example")
        t2 = Ticket(subject="other", body="body text here", customer_email="e@f.example")
        s.add_all([t, t2])
        await s.flush()
        s.add(AgentRun(id="11111111-1111-1111-1111-111111111111", ticket_id=t.id, status="waiting_approval"))
        await s.flush()
        a = Approval(run_id="11111111-1111-1111-1111-111111111111", ticket_id=t.id, action=action, status=status,
                     payload={"customer_reply": "approved text"})
        s.add(a)
        await s.flush()
        return t.id, t2.id, a.id


async def call(tool, args):
    async with Client(mcp) as c:
        r = await c.call_tool(tool, args)
    return r.is_error, " ".join(getattr(x, "text", "") for x in r.content)


async def test_mcp_lists_only_allowlisted_tools():
    async with Client(mcp) as c:
        tools = {t.name for t in (await c.list_tools()).tools}
    ticket_tools = {"close_ticket", "send_customer_reply", "escalate_ticket"}
    # NEXUS added device tools; the set stays an explicit allowlist (read-only diagnostics, simulated fixes, verification) with no
    # shell or generic "run" tool
    device_tools = {"get_device_inventory", "get_device_health", "get_process_status", "check_network", "check_dns", "check_service_status",
                    "get_disk_usage", "get_security_posture", "get_update_status", "restart_simulated_service", "clear_simulated_temp_files",
                    "repair_simulated_dns", "restart_simulated_app", "reconnect_simulated_vpn", "verify_remediation",
                    "apply_simulated_engineer_fix", "verify_device_checks"}
    assert tools == ticket_tools | device_tools
    assert not any(w in t for t in tools for w in ("shell", "exec", "command", "run_"))


@pytest.mark.parametrize("status", ["pending", "rejected"])
async def test_mcp_denies_unapproved_actions(status):
    tid, _, aid = await _setup(status=status)
    err, text = await call("close_ticket", {"ticket_id": tid, "approval_id": aid})
    assert err and "DENIED" in text and status in text
    async with session_scope() as s:
        assert (await s.get(Ticket, tid)).status == "open"


async def test_mcp_denies_fabricated_mismatched_or_reused_approvals():
    tid, other, aid = await _setup()
    assert (await call("close_ticket", {"ticket_id": tid, "approval_id": 9999}))[0]                   # fabricated id
    err, text = await call("close_ticket", {"ticket_id": other, "approval_id": aid})                   # other ticket
    assert err and "DENIED" in text
    err, text = await call("send_customer_reply", {"ticket_id": tid, "approval_id": aid})              # other action
    assert err and "DENIED" in text
    assert (await call("close_ticket", {"ticket_id": tid, "approval_id": aid}))[0] is False            # legit, once
    err, text = await call("close_ticket", {"ticket_id": tid, "approval_id": aid})                     # replay
    assert err and "already used" in text


async def test_mcp_escalation_allowlist():
    tid, _, _ = await _setup()
    err, text = await call("escalate_ticket", {"ticket_id": tid, "team": "the-ceo", "reason": "x"})
    assert err and "unknown escalation team" in text
    assert (await call("escalate_ticket", {"ticket_id": tid, "team": "tier2", "reason": "x"}))[0] is False


def test_chunking_keeps_title_and_sections():
    md = "# Title\n\nIntro text.\n\n## First\nA.\n\nB.\n\n## Second\nC."
    chunks = chunk_markdown("doc", md)
    assert [c.chunk_id for c in chunks] == ["doc#overview", "doc#first", "doc#second"]
    assert all(c.title == "Title" for c in chunks) and chunks[1].text == "A.\n\nB."


def test_kb_files_produce_unique_chunk_ids():
    chunks = load_kb(KB_DIR)
    ids = [c.chunk_id for c in chunks]
    assert len(ids) == len(set(ids)) and len({c.doc_id for c in chunks}) >= 15


async def test_ingest_is_idempotent_and_prunes_removed_docs(qdrant):
    kb = KnowledgeBase(qdrant, HashEmbedder(), "kb_test")
    chunks = load_kb(KB_DIR)
    await kb.ingest(chunks)
    n = await kb.count()
    await kb.ingest(chunks)
    assert await kb.count() == n
    res = await kb.ingest([c for c in chunks if c.doc_id != "billing-refund-policy"])
    assert res["removed"] > 0 and await kb.count() < n


async def test_search_returns_sources_and_respects_threshold(qdrant):
    kb = KnowledgeBase(qdrant, HashEmbedder(), "kb_test2")
    await kb.ingest(load_kb(KB_DIR))
    hits = await kb.search("password reset email never arrives", top_k=3)
    assert hits and hits[0].doc_id == "login-password-reset" and hits[0].score >= hits[-1].score
    assert await kb.search("password reset", top_k=3, min_score=0.999) == []
