"""NEXUS enterprise domain: organizations, people, devices, conversations, incidents, remediation, workforce, events.

Additive to the original support tables (tickets, agent_runs, approvals, ...). Rules:
- UUID ids and UTC timestamps for every new entity; JSONB for structured evidence and agent output.
- Every tenant-owned row carries organization_id (directly or through its incident/device), and every API query filters by it.
- An incident links to a ticket and a NEXUS run links to agent_runs, so the existing ticket/run/approval machinery is reused,
  not duplicated.
- Anything produced by the simulator is marked (devices.environment == "simulated", employees.is_simulated, *.source).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, JsonType, TimestampMixin


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    # e.g. {"autonomous_r1": true, "approval_ttl_minutes": 30, "accept_sla_minutes": 15}
    settings: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Employee(TimestampMixin, Base):
    """Employees, IT engineers and managers. Engineers are employees with role 'engineer'."""

    __tablename__ = "employees"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254))
    department: Mapped[str | None] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(20), default="employee")  # employee|engineer|it_manager
    team: Mapped[str | None] = mapped_column(String(40))  # service_desk|network|endpoint|security
    title: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active|inactive
    availability: Mapped[str] = mapped_column(String(16), default="available")  # available|busy|offline (engineers)
    max_concurrent: Mapped[int] = mapped_column(Integer, default=3)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)  # synthetic demo person, never a real employee
    __table_args__ = (
        UniqueConstraint("organization_id", "email", name="uq_employees_org_email"),
        Index("ix_employees_org_role", "organization_id", "role"),
    )


class Skill(Base):
    __tablename__ = "skills"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    category: Mapped[str] = mapped_column(String(40))
    requires_certification: Mapped[bool] = mapped_column(Boolean, default=False)


class EmployeeSkill(Base):
    __tablename__ = "employee_skills"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"))
    proficiency: Mapped[int] = mapped_column(Integer, default=3)  # 1..5
    certified_until: Mapped[date | None] = mapped_column(Date)
    __table_args__ = (UniqueConstraint("employee_id", "skill_id", name="uq_employee_skill"),)


class Device(TimestampMixin, Base):
    __tablename__ = "devices"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    hostname: Mapped[str] = mapped_column(String(80))
    os_type: Mapped[str] = mapped_column(String(16))  # windows|linux|macos
    os_version: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(80))
    # simulated: virtual state in `state`; host_probe: real read-only diagnostics via the host probe; container: the MCP container
    environment: Mapped[str] = mapped_column(String(16), default="simulated")
    status: Mapped[str] = mapped_column(String(16), default="online")  # online|offline|degraded
    state: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # simulated devices only
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("organization_id", "hostname", name="uq_devices_org_hostname"),)


class DeviceMetric(Base):
    __tablename__ = "device_metrics"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    cpu_usage: Mapped[float | None] = mapped_column(Float)
    memory_usage: Mapped[float | None] = mapped_column(Float)
    disk_usage: Mapped[float | None] = mapped_column(Float)
    battery: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(16))  # real|simulated
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (Index("ix_device_metrics_device_time", "device_id", "collected_at"),)


class DeviceDiagnostic(Base):
    __tablename__ = "device_diagnostics"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), index=True)
    run_id: Mapped[str | None] = mapped_column(String(36))
    diagnostic_type: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="completed")  # completed|failed
    result: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    evidence: Mapped[list[Any]] = mapped_column(JsonType, default=list)
    source: Mapped[str] = mapped_column(String(16))  # real|simulated
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"))
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL", use_alter=True, name="fk_conversations_incident_id")
    )
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|diagnosing|waiting_approval|escalated|resolved|failed


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    sender: Mapped[str] = mapped_column(String(16))  # employee|assistant|system
    content: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JsonType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (Index("ix_chat_messages_conv", "conversation_id", "id"),)


class Incident(TimestampMixin, Base):
    __tablename__ = "incidents"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id", ondelete="SET NULL"), index=True)
    employee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id", ondelete="SET NULL"), index=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    run_id: Mapped[str | None] = mapped_column(String(36))  # latest NEXUS workflow run (agent_runs.id)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str | None] = mapped_column(String(30))
    severity: Mapped[str | None] = mapped_column(String(10))
    # open|diagnosing|awaiting_approval|remediating|escalated|assigned|in_progress|resolved|closed|failed
    status: Mapped[str] = mapped_column(String(20), default="open")
    resolution: Mapped[str | None] = mapped_column(String(20))  # autonomous|engineer|null
    root_cause: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    required_skills: Mapped[list[str]] = mapped_column(JsonType, default=list)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (Index("ix_incidents_org_status_created", "organization_id", "status", "created_at"),)


class DiagnosticReport(Base):
    __tablename__ = "diagnostic_reports"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str | None] = mapped_column(String(36))
    agent_name: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="completed")
    findings: Mapped[list[Any]] = mapped_column(JsonType, default=list)
    confidence: Mapped[float | None] = mapped_column(Float)
    evidence: Mapped[list[Any]] = mapped_column(JsonType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RemediationPlan(TimestampMixin, Base):
    __tablename__ = "remediation_plans"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    run_id: Mapped[str | None] = mapped_column(String(36))
    issue_code: Mapped[str] = mapped_column(String(40))
    action_id: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    risk_level: Mapped[str] = mapped_column(String(4))  # R0|R1|R2|R3
    plan: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # steps, prerequisites, impact, expected_state
    rollback_plan: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    # proposed|policy_validation|awaiting_approval|approved|rejected|expired|blocked|executed|failed|verified|unverified
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
    policy: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # the deterministic decision and why
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("approvals.id", ondelete="SET NULL"))


class RemediationExecution(Base):
    __tablename__ = "remediation_executions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("remediation_plans.id", ondelete="CASCADE"), index=True)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("approvals.id", ondelete="SET NULL"))
    execution_mode: Mapped[str] = mapped_column(String(16))  # simulated|real
    status: Mapped[str] = mapped_column(String(16))  # executed|failed
    result: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    before_state: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    after_state: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DeviceVerification(Base):
    __tablename__ = "device_verifications"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("remediation_plans.id", ondelete="SET NULL"))
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    checks: Mapped[list[Any]] = mapped_column(JsonType, default=list)  # [{check, expected, actual, passed}]
    before_state: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    after_state: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    success: Mapped[bool] = mapped_column(Boolean)
    verified_by: Mapped[str] = mapped_column(String(60), default="verification_agent")
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EngineerAssignment(Base):
    __tablename__ = "engineer_assignments"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    matching_score: Mapped[float] = mapped_column(Float)
    breakdown: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # K, A, W, H, C and the candidates considered
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="assigned", index=True)  # assigned|accepted|rejected|expired|completed
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    response_note: Mapped[str | None] = mapped_column(Text)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    accept_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TechnicianTask(TimestampMixin, Base):
    __tablename__ = "technician_tasks"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=_uuid)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    assignment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engineer_assignments.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"))
    playbook: Mapped[str] = mapped_column(String(40))
    task_name: Mapped[str] = mapped_column(String(120))
    task_state: Mapped[str] = mapped_column(String(24))  # one of TECHNICIAN_STATES
    sequence: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|active|done|failed
    result: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True)


class NexusEvent(Base):
    """Append-only domain event log; `seq` gives SSE resume (Last-Event-ID), `event_id` is the public id."""

    __tablename__ = "nexus_events"
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid, default=_uuid, unique=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    incident_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    run_id: Mapped[str | None] = mapped_column(String(36))
    event_type: Mapped[str] = mapped_column(String(48))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        Index("ix_nexus_events_org_seq", "organization_id", "seq"),
        Index("ix_nexus_events_incident_seq", "incident_id", "seq"),
        Index("ix_nexus_events_conv_seq", "conversation_id", "seq"),
    )


TECHNICIAN_STATES = [
    "available",
    "ticket_assigned",
    "reviewing_diagnostics",
    "investigating",
    "requesting_approval",
    "performing_repair",
    "verifying",
    "completed",
    "blocked",
]
