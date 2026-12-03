"""Request/response contracts for the REST API."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .agent import Category, Urgency

TicketStatus = Literal["open", "in_progress", "waiting_approval", "escalated", "resolved", "closed"]
RunStatus = Literal["queued", "running", "waiting_approval", "completed", "rejected", "failed", "insufficient_evidence"]


class TicketCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=8000)
    customer_email: EmailStr
    channel: Literal["web", "email", "chat", "phone"] = "web"

    @field_validator("subject", "body")
    @classmethod
    def strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class TicketUpdate(BaseModel):
    """Manual edits by an operator. Status changes that need a tool (close, reply) are not allowed here."""
    subject: str | None = Field(default=None, min_length=3, max_length=200)
    category: Category | None = None
    urgency: Urgency | None = None
    assignee: str | None = Field(default=None, max_length=80)
    status: Literal["open", "in_progress"] | None = None


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    subject: str
    body: str
    customer_email: str
    channel: str
    status: str
    category: str | None
    urgency: str | None
    severity: str | None
    assignee: str | None
    escalation_team: str | None
    created_at: datetime
    updated_at: datetime
    latest_run_id: str | None = None
    latest_run_status: str | None = None


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    ticket_id: int
    status: str
    current_node: str | None
    result: dict[str, Any] | None
    error: str | None
    trace_id: str | None
    trace_url: str | None = None
    model: str | None
    prompt_tokens: int
    completion_tokens: int
    created_at: datetime
    updated_at: datetime
    pending_approval: ApprovalOut | None = None
    tool_calls: list[ToolCallOut] = []


class ToolCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tool: str
    arguments: dict[str, Any]
    status: str
    result: dict[str, Any] | None
    error: str | None
    approval_id: int | None
    duration_ms: int
    created_at: datetime


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    run_id: str
    ticket_id: int
    action: str
    payload: dict[str, Any]
    status: str
    decided_by: str | None
    decision_note: str | None
    decided_at: datetime | None
    created_at: datetime
    ticket_subject: str | None = None
    ticket_urgency: str | None = None


class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]
    approver: str = Field(min_length=2, max_length=80, pattern=r"^[\w .'@-]+$")
    note: str | None = Field(default=None, max_length=500)


class TicketEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ticket_id: int
    run_id: str | None
    actor: str
    kind: str
    data: dict[str, Any]
    created_at: datetime


class OutboxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ticket_id: int
    approval_id: int
    to_address: str
    subject: str
    body: str
    created_at: datetime


class Stats(BaseModel):
    open_tickets: int
    urgent_tickets: int
    pending_approvals: int
    escalated: int
    resolved: int
    by_status: dict[str, int]
    by_category: dict[str, int]
    by_urgency: dict[str, int]
    runs_by_status: dict[str, int]


RunOut.model_rebuild()
