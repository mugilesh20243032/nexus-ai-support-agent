"""Structured outputs the model must return in the NEXUS workflow (validated before use)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ...device_gateway.actions import ISSUE_CODES

ItCategory = Literal["performance", "storage", "network", "vpn", "application", "os_service", "security", "hardware", "access", "other"]
IssueCode = Literal[ISSUE_CODES]  # type: ignore[valid-type]
IT_CATEGORIES: tuple[str, ...] = ItCategory.__args__  # type: ignore[attr-defined]


class Triage(BaseModel):
    category: ItCategory
    secondary_categories: list[ItCategory] = Field(default_factory=list, max_length=3)
    severity: Literal["sev1", "sev2", "sev3", "sev4"]
    urgency: Literal["low", "medium", "high", "critical"]
    symptoms: list[str] = Field(default_factory=list, max_length=6, description="short phrases quoted or paraphrased from the message")
    summary: str = Field(max_length=200, description="one sentence restating the problem")
    in_scope: bool = Field(description="false if this is not an IT/device support request")
    confidence: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _distinct_secondary(self) -> Triage:
        """Small models often repeat the primary category as a secondary one; keep the list distinct and ordered."""
        self.secondary_categories = [c for c in dict.fromkeys(self.secondary_categories) if c != self.category]
        return self


class RootCauseIssue(BaseModel):
    issue_code: IssueCode
    finding_ids: list[str] = Field(description="ids of the findings that prove this issue")
    chunk_ids: list[str] = Field(default_factory=list, description="knowledge chunk_ids that describe the fix")
    explanation: str = Field(max_length=300)
    confidence: float = Field(ge=0, le=1)


class RootCause(BaseModel):
    issues: list[RootCauseIssue] = Field(default_factory=list, max_length=5)
    summary: str = Field(max_length=400, description="technical summary for IT staff")
    employee_explanation: str = Field(max_length=500, description="plain-language explanation for the employee, no promises")
