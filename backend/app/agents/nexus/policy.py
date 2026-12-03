"""Deterministic risk and authorization policy for device actions. The model never decides any of this.

R0 read-only      runs automatically (diagnostics only, never planned as a fix)
R1 low impact     authorized by policy when the organization enables autonomous_r1, otherwise needs a human
R2 moderate       always needs an explicit human approval
R3 critical       blocked: routed to an authorized specialist; no approval can unblock it
Also blocked: any action on a real (non-simulated) device, and every automated fix on a device with a security issue
(the Security Agent forces escalation so a compromised machine isn't changed before the security team looks at it).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...device_gateway.actions import CATALOG, SECURITY_ISSUES


@dataclass(frozen=True)
class Decision:
    outcome: str  # auto | approval | blocked
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {"outcome": self.outcome, "reason": self.reason}


def decide(action_id: str, *, device_environment: str, open_issue_codes: set[str], org_settings: dict[str, Any]) -> Decision:
    action = CATALOG.get(action_id)
    if action is None:
        return Decision("blocked", f"{action_id} is not in the action allowlist")
    if action.risk == "R3" or not action.executable:
        return Decision("blocked", f"{action.title} is R3 (critical): only an authorized specialist may do it")
    if open_issue_codes & SECURITY_ISSUES:
        return Decision("blocked", "A security issue is open on this device: automated changes are frozen until security reviews it")
    if device_environment != "simulated":
        return Decision("blocked", "Real device remediation is disabled; this device is read-only")
    if action.risk == "R1":
        if org_settings.get("autonomous_r1", False):
            return Decision("auto", "R1 (low impact) and the organization allows autonomous R1 actions")
        return Decision("approval", "R1, but this organization requires a human for every change")
    return Decision("approval", "R2 (moderate impact): needs an explicit human approval")
