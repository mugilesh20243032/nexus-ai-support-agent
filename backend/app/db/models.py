"""Durable application state: tickets, agent runs and their events, tool calls, approvals, audit history, outbox."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(),
                                                 nullable=False)


class Ticket(TimestampMixin, Base):
    __tablename__ = "tickets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    customer_email: Mapped[str] = mapped_column(String(254))
    channel: Mapped[str] = mapped_column(String(20), default="web")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)   # open|in_progress|waiting_approval|escalated|resolved|closed
    category: Mapped[str | None] = mapped_column(String(30), index=True)
    urgency: Mapped[str | None] = mapped_column(String(10), index=True)          # low|medium|high|critical
    severity: Mapped[str | None] = mapped_column(String(10))                     # sev4..sev1
    assignee: Mapped[str | None] = mapped_column(String(80))
    escalation_team: Mapped[str | None] = mapped_column(String(40))
    runs: Mapped[list[AgentRun]] = relationship(back_populates="ticket", order_by="AgentRun.id.desc()")


class TicketEvent(Base):
    """Append-only audit trail for everything that happens to a ticket."""
    __tablename__ = "ticket_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str | None] = mapped_column(String(36))
    actor: Mapped[str] = mapped_column(String(80))           # "user:<name>", "agent", "system", "tool:<name>"
    # created|updated|classified|run_started|approval_requested|approval_decided|tool_executed|run_finished|...
    kind: Mapped[str] = mapped_column(String(40))
    data: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentRun(TimestampMixin, Base):
    __tablename__ = "agent_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)        # uuid; also the LangGraph thread id
    kind: Mapped[str] = mapped_column(String(16), default="support", server_default="support")   # support|nexus
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    # queued|running|waiting_approval|completed|rejected|failed|insufficient_evidence
    current_node: Mapped[str | None] = mapped_column(String(40))
    result: Mapped[dict[str, Any] | None] = mapped_column(JsonType)        # classification, evidence, resolution, action
    error: Mapped[str | None] = mapped_column(Text)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(80))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    ticket: Mapped[Ticket] = relationship(back_populates="runs")


class RunEvent(Base):
    """Real progress events per graph node, streamed to the UI over SSE."""
    __tablename__ = "run_events"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(20))            # node|status|tool|approval|error
    node: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str | None] = mapped_column(String(24))
    data: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (Index("ix_run_events_run_seq", "run_id", "seq"),)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str] = mapped_column(String(40))
    arguments: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(String(16))          # succeeded|failed|denied
    result: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    error: Mapped[str | None] = mapped_column(Text)
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("approvals.id"))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Approval(TimestampMixin, Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(40))          # close_ticket|send_customer_reply|<remediation action_id>
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)    # exactly what will run if approved
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)   # pending|approved|rejected|consumed|expired
    # NEXUS device actions: an approval is scoped to one plan on one device, expires, and is consumed once (re-checked by MCP)
    organization_id: Mapped[Any | None] = mapped_column(Uuid, ForeignKey("organizations.id", ondelete="CASCADE"))
    device_id: Mapped[Any | None] = mapped_column(Uuid, ForeignKey("devices.id", ondelete="CASCADE"))
    plan_id: Mapped[Any | None] = mapped_column(Uuid)
    risk_level: Mapped[str | None] = mapped_column(String(4))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OutboxMessage(Base):
    """Simulated external communication. Nothing is ever emailed; the UI shows what would have been sent."""
    __tablename__ = "outbox_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    approval_id: Mapped[int] = mapped_column(ForeignKey("approvals.id"))
    to_address: Mapped[str] = mapped_column(String(254))
    subject: Mapped[str] = mapped_column(String(250))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# NEXUS tables share this metadata (Alembic and tests see one schema)
from . import nexus_models  # noqa: E402,F401
