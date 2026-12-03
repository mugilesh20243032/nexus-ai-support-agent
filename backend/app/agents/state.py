from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypedDict

from ..config import Settings
from ..shared.llm import LLMClient
from ..tools.knowledge_search import KnowledgeBase
from ..tools.ticket_actions import TicketActions


class SupportState(TypedDict, total=False):
    run_id: str
    ticket_id: int
    ticket: dict[str, Any]
    classification: dict[str, Any]
    evidence: list[dict[str, Any]]
    retrieval_status: str            # ok | insufficient
    investigation: dict[str, Any] | None
    resolution: dict[str, Any]
    grounded: bool
    policy_notes: list[str]
    approval_id: int | None
    decision: str | None             # approve | reject
    action_result: dict[str, Any] | None
    final_status: str


# keys copied into agent_runs.result after every node: what the UI and the evaluation read
PUBLIC_KEYS = ("classification", "evidence", "retrieval_status", "investigation", "resolution", "grounded", "policy_notes",
               "approval_id", "decision", "action_result", "final_status")

NODES = [
    ("classify_ticket", "Classify ticket"),
    ("retrieve_knowledge", "Retrieve knowledge"),
    ("investigate_issue", "Investigate issue"),
    ("draft_resolution", "Draft resolution"),
    ("apply_policy", "Safety policy"),
    ("human_approval", "Human approval"),
    ("execute_action", "Execute action"),
    ("finalize", "Finalize"),
]


@dataclass
class AgentDeps:
    llm: LLMClient
    kb: KnowledgeBase
    actions: TicketActions
    settings: Settings
