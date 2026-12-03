"""Structured LLM outputs. Every model response is validated against these before the workflow uses it."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["billing", "login", "bug", "outage", "feature_request", "account", "security"]
Urgency = Literal["low", "medium", "high", "critical"]
Severity = Literal["sev4", "sev3", "sev2", "sev1"]
Action = Literal["close_ticket", "send_customer_reply", "escalate_ticket", "none"]

CATEGORIES: tuple[str, ...] = Category.__args__  # type: ignore[attr-defined]
URGENCIES: tuple[str, ...] = Urgency.__args__  # type: ignore[attr-defined]


class TicketClassification(BaseModel):
    category: Category
    urgency: Urgency
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(max_length=300, description="One short sentence. No hidden reasoning.")


class Evidence(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    section: str
    text: str
    score: float


class Investigation(BaseModel):
    summary: str = Field(max_length=600)
    likely_cause: str = Field(max_length=300)
    evidence_ids: list[str] = Field(default_factory=list, description="chunk_ids that support this diagnosis")
    confidence: float = Field(ge=0, le=1)


class ResolutionDraft(BaseModel):
    customer_reply: str = Field(max_length=2000)
    internal_steps: list[str] = Field(default_factory=list, max_length=8)
    proposed_action: Action
    action_reason: str = Field(max_length=300)
    cited_chunk_ids: list[str] = Field(default_factory=list)
