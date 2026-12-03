"""Skill-based engineer matching. Deterministic: hard eligibility filters first, then a weighted ranking.

S = wK*K + wA*A + wW*W + wH*H + wC*C, every factor 0-100 (weights from settings.match_weights):
  K skill match      mean proficiency over the required skills (x20)
  A availability     available 100, busy 40 (offline is filtered out)
  W workload         share of free capacity: (1 - active/max) x 100
  H history          (completed + 1) / (completed + rejected + expired + 2) x 100: a smoothed track record, 50 with no history
  C certification    share of required skills whose certification (where one is required) is valid today
S ranks candidates; it is not a probability that the engineer will fix the incident.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.nexus_models import Employee, EmployeeSkill, EngineerAssignment, Skill

ACTIVE = ("assigned", "accepted")


@dataclass
class Profile:
    employee: Employee
    skills: dict[str, dict[str, Any]]  # name -> {proficiency, certified_until, requires_certification}
    active: int = 0
    completed: int = 0
    declined: int = 0  # rejected + expired

    @property
    def history(self) -> float:
        return round((self.completed + 1) / (self.completed + self.declined + 2) * 100, 1)


@dataclass
class Candidate:
    engineer_id: uuid.UUID
    name: str
    eligible: bool
    reasons: list[str] = field(default_factory=list)  # why not eligible
    score: float = 0.0
    factors: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "engineer_id": str(self.engineer_id),
            "name": self.name,
            "eligible": self.eligible,
            "excluded_because": self.reasons,
            "score": self.score,
            "factors": self.factors,
        }


async def profiles(s: AsyncSession, organization_id: uuid.UUID, engineer_id: uuid.UUID | None = None) -> list[Profile]:
    q = select(Employee).where(Employee.organization_id == organization_id, Employee.role == "engineer")
    if engineer_id:
        q = q.where(Employee.id == engineer_id)
    engs = list((await s.execute(q.order_by(Employee.name))).scalars())
    if not engs:
        return []
    ids = [e.id for e in engs]
    sk: dict[uuid.UUID, dict[str, dict[str, Any]]] = {i: {} for i in ids}
    for es, k in (
        await s.execute(select(EmployeeSkill, Skill).join(Skill, Skill.id == EmployeeSkill.skill_id).where(EmployeeSkill.employee_id.in_(ids)))
    ).all():
        sk[es.employee_id][k.name] = {
            "proficiency": es.proficiency,
            "certified_until": es.certified_until,
            "requires_certification": k.requires_certification,
            "category": k.category,
        }
    counts: dict[uuid.UUID, dict[str, int]] = {i: {} for i in ids}
    for emp, status, n in (
        await s.execute(
            select(EngineerAssignment.employee_id, EngineerAssignment.status, func.count())
            .where(EngineerAssignment.employee_id.in_(ids))
            .group_by(EngineerAssignment.employee_id, EngineerAssignment.status)
        )
    ).all():
        counts[emp][status] = n
    out = []
    for e in engs:
        c = counts[e.id]
        out.append(
            Profile(
                e,
                sk[e.id],
                active=sum(c.get(x, 0) for x in ACTIVE),
                completed=c.get("completed", 0),
                declined=c.get("rejected", 0) + c.get("expired", 0),
            )
        )
    return out


def certified(info: dict[str, Any], today: date) -> bool:
    if not info["requires_certification"]:
        return True
    return info["certified_until"] is not None and info["certified_until"] >= today


def evaluate(
    p: Profile, required: list[str], weights: dict[str, float], today: date | None = None, excluded: set[uuid.UUID] | None = None
) -> Candidate:
    today = today or date.today()
    e = p.employee
    c = Candidate(e.id, e.name, eligible=True)
    # ---- hard eligibility filters (a high score can never compensate for these)
    if excluded and e.id in excluded:
        c.reasons.append("already declined or timed out on this incident")
    if e.status != "active":
        c.reasons.append("inactive")
    if e.availability == "offline":
        c.reasons.append("offline")
    if p.active >= e.max_concurrent:
        c.reasons.append(f"at capacity ({p.active}/{e.max_concurrent})")
    missing = [r for r in required if r not in p.skills or p.skills[r]["proficiency"] < 2]
    if missing:
        c.reasons.append(f"missing skill: {', '.join(missing)}")
    lapsed = [r for r in required if r in p.skills and not certified(p.skills[r], today)]
    if lapsed:
        c.reasons.append(f"certification missing or expired: {', '.join(lapsed)}")
    c.eligible = not c.reasons
    # ---- ranking factors (computed for everyone, so the UI can explain exclusions too)
    req = required or []
    k = sum(p.skills.get(r, {}).get("proficiency", 0) for r in req) / len(req) * 20 if req else 50.0
    a = {"available": 100.0, "busy": 40.0}.get(e.availability, 0.0)
    w = max(0.0, (1 - p.active / max(e.max_concurrent, 1)) * 100)
    h = p.history
    cert = (sum(1 for r in req if r in p.skills and certified(p.skills[r], today)) / len(req) * 100) if req else 100.0
    c.factors = {"K": round(k, 1), "A": a, "W": round(w, 1), "H": h, "C": round(cert, 1)}
    c.score = round(sum(weights[f] * v for f, v in c.factors.items()), 1)
    return c


def explain(best: Candidate, required: list[str], others: list[Candidate]) -> str:
    f = best.factors
    ruled_out = [f"{o.name} ({'; '.join(o.reasons)})" for o in others if not o.eligible][:3]
    text = (
        f"{best.name} meets every requirement ({', '.join(required) or 'general support'}) and ranks highest: score {best.score} "
        f"(skill {f['K']}, availability {f['A']}, workload {f['W']}, history {f['H']}, certification {f['C']})."
    )
    if ruled_out:
        text += " Not eligible: " + ", ".join(ruled_out) + "."
    return text


async def rank(
    s: AsyncSession, organization_id: uuid.UUID, required: list[str], weights: dict[str, float], excluded: set[uuid.UUID] | None = None
) -> list[Candidate]:
    cands = [evaluate(p, required, weights, excluded=excluded) for p in await profiles(s, organization_id)]
    return sorted(cands, key=lambda c: (not c.eligible, -c.score, c.name))
