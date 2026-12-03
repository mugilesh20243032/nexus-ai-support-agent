"""NEXUS request/response contracts."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

Role = Literal["employee", "engineer", "it_manager"]
OsType = Literal["windows", "linux", "macos"]
Environment = Literal["simulated", "host_probe", "container"]


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _strip(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("must not be blank")
    return v


# ---------------------------------------------------------------- people
class IdentityOut(_Out):
    id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str | None = None
    name: str
    email: str
    role: str
    team: str | None
    title: str | None
    department: str | None
    is_simulated: bool


class SkillLevel(BaseModel):
    skill: str = Field(min_length=2, max_length=60)
    proficiency: int = Field(ge=1, le=5)
    certified_until: date | None = None


class EngineerCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    team: Literal["service_desk", "network", "endpoint", "security"]
    title: str | None = Field(default=None, max_length=80)
    max_concurrent: int = Field(3, ge=1, le=20)
    is_simulated: bool = True
    skills: list[SkillLevel] = Field(default_factory=list, max_length=30)

    _n = field_validator("name")(classmethod(lambda cls, v: _strip(v)))


class SkillsUpdate(BaseModel):
    skills: list[SkillLevel] = Field(max_length=30)


class AvailabilityUpdate(BaseModel):
    availability: Literal["available", "busy", "offline"]


class EngineerOut(_Out):
    id: uuid.UUID
    name: str
    email: str
    team: str | None
    title: str | None
    availability: str
    max_concurrent: int
    is_simulated: bool
    skills: list[dict[str, Any]] = []
    active_assignments: int = 0
    resolved: int = 0
    history_score: float = 0.0


# ---------------------------------------------------------------- devices
class DeviceCreate(BaseModel):
    hostname: str = Field(min_length=2, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]*$")
    os_type: OsType
    os_version: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    environment: Environment = "simulated"
    owner_id: uuid.UUID | None = None
    profile: str | None = Field(default=None, max_length=40, description="simulated devices: a fault profile, e.g. healthy, slow_vpn")


class DeviceOut(_Out):
    id: uuid.UUID
    organization_id: uuid.UUID
    owner_id: uuid.UUID | None
    owner_name: str | None = None
    hostname: str
    os_type: str
    os_version: str | None
    model: str | None
    environment: str
    status: str
    last_seen_at: datetime | None
    created_at: datetime
    simulated: bool = True


class MetricOut(_Out):
    cpu_usage: float | None
    memory_usage: float | None
    disk_usage: float | None
    battery: float | None
    source: str
    collected_at: datetime


class DiagnosticOut(_Out):
    id: uuid.UUID
    device_id: uuid.UUID
    incident_id: uuid.UUID | None
    run_id: str | None
    diagnostic_type: str
    status: str
    result: dict[str, Any]
    evidence: list[Any]
    source: str
    created_at: datetime


class DiagnosticsRequest(BaseModel):
    checks: list[str] | None = Field(default=None, max_length=12, description="omit for the standard read-only set")


# ---------------------------------------------------------------- conversations
class ConversationCreate(BaseModel):
    device_id: uuid.UUID | None = None
    message: str | None = Field(default=None, min_length=3, max_length=4000)


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    device_id: uuid.UUID | None = None

    _c = field_validator("content")(classmethod(lambda cls, v: _strip(v)))


class MessageOut(_Out):
    id: int
    conversation_id: uuid.UUID
    sender: str
    content: str
    meta: dict[str, Any]
    created_at: datetime


class ConversationOut(_Out):
    id: uuid.UUID
    employee_id: uuid.UUID
    device_id: uuid.UUID | None
    incident_id: uuid.UUID | None
    status: str
    created_at: datetime
    updated_at: datetime
    run_id: str | None = None
    run_status: str | None = None


# ---------------------------------------------------------------- incidents
class IncidentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=8000)
    device_id: uuid.UUID | None = None
    severity: Literal["sev1", "sev2", "sev3", "sev4"] | None = None

    _t = field_validator("title", "description")(classmethod(lambda cls, v: _strip(v)))


class IncidentOut(_Out):
    id: uuid.UUID
    organization_id: uuid.UUID
    ticket_id: int | None
    employee_id: uuid.UUID | None
    employee_name: str | None = None
    device_id: uuid.UUID | None
    device_hostname: str | None = None
    conversation_id: uuid.UUID | None
    run_id: str | None
    title: str
    description: str
    category: str | None
    severity: str | None
    status: str
    resolution: str | None
    root_cause: dict[str, Any] | None
    required_skills: list[str]
    sla_due_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    assigned_engineer: str | None = None


class EscalateIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    required_skills: list[str] | None = Field(default=None, max_length=10)


class ReportOut(_Out):
    id: uuid.UUID
    agent_name: str
    status: str
    findings: list[Any]
    confidence: float | None
    evidence: list[Any]
    run_id: str | None
    created_at: datetime


class PlanOut(_Out):
    id: uuid.UUID
    incident_id: uuid.UUID
    device_id: uuid.UUID
    run_id: str | None
    issue_code: str
    action_id: str
    params: dict[str, Any]
    risk_level: str
    plan: dict[str, Any]
    rollback_plan: dict[str, Any]
    status: str
    policy: dict[str, Any]
    approval_id: int | None
    created_at: datetime
    updated_at: datetime
    executions: list[dict[str, Any]] = []
    verification: dict[str, Any] | None = None
    incident_title: str | None = None
    device_hostname: str | None = None


class DecisionIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class VerificationOut(_Out):
    id: uuid.UUID
    incident_id: uuid.UUID
    plan_id: uuid.UUID | None
    device_id: uuid.UUID
    checks: list[Any]
    before_state: dict[str, Any]
    after_state: dict[str, Any]
    success: bool
    verified_by: str
    verified_at: datetime


# ---------------------------------------------------------------- workforce
class AssignmentOut(_Out):
    id: uuid.UUID
    incident_id: uuid.UUID
    employee_id: uuid.UUID
    engineer_name: str | None = None
    incident_title: str | None = None
    matching_score: float
    breakdown: dict[str, Any]
    reason: str
    status: str
    attempt: int
    response_note: str | None
    assigned_at: datetime
    accept_deadline: datetime | None
    responded_at: datetime | None


class AssignIn(BaseModel):
    engineer_id: uuid.UUID | None = Field(default=None, description="omit to let the matching engine choose")


class RespondIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class TaskOut(_Out):
    id: uuid.UUID
    incident_id: uuid.UUID
    assignment_id: uuid.UUID
    employee_id: uuid.UUID
    playbook: str
    task_name: str
    task_state: str
    sequence: int
    status: str
    result: dict[str, Any] | None
    is_simulated: bool
    created_at: datetime
    updated_at: datetime


class SimulationIn(BaseModel):
    mode: Literal["automatic", "interactive"]
