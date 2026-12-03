from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Request
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.nexus_models import Employee, EmployeeSkill, Organization, Skill
from ..db.session import get_session
from ..schemas.nexus import AvailabilityUpdate, EngineerCreate, EngineerOut, IdentityOut, SkillLevel, SkillsUpdate
from ..shared.errors import AppError, Conflict, Forbidden, NotFound
from ..workforce import matching
from .deps import write_guard
from .identity import Actor, current_actor, parse_uuid, require_role, same_org

router = APIRouter(prefix="/api/v1", tags=["people"])


@router.get("/identities", response_model=list[IdentityOut])
async def identities(request: Request, s: AsyncSession = Depends(get_session, scope="function")):
    """Development identities for the 'acting as' switcher. Disabled when NEXUS_DEV_IDENTITIES=false."""
    if not request.app.state.settings.nexus_dev_identities:
        raise Forbidden("Development identities are disabled")
    rows = (
        await s.execute(
            select(Employee, Organization.name)
            .join(Organization, Organization.id == Employee.organization_id)
            .where(Employee.status == "active")
            .order_by(Organization.name, Employee.role.desc(), Employee.name)
        )
    ).all()
    out = []
    for e, org in rows:
        o = IdentityOut.model_validate(e)
        o.organization_name = org
        out.append(o)
    return out


@router.get("/me", response_model=IdentityOut)
async def me(actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    e = await s.get(Employee, actor.employee_id)
    o = IdentityOut.model_validate(e)
    org = await s.get(Organization, actor.organization_id)
    o.organization_name = org.name if org else None
    return o


def engineer_out(p: matching.Profile) -> EngineerOut:
    o = EngineerOut.model_validate(p.employee)
    o.skills = [
        {
            "skill": k,
            "proficiency": v["proficiency"],
            "certified_until": v["certified_until"],
            "requires_certification": v["requires_certification"],
            "certified": matching.certified(v, date.today()),
        }
        for k, v in sorted(p.skills.items())
    ]
    o.active_assignments, o.resolved, o.history_score = p.active, p.completed, p.history
    return o


@router.get("/engineers", response_model=list[EngineerOut])
async def engineers(actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    return [engineer_out(p) for p in await matching.profiles(s, actor.organization_id)]


@router.get("/engineers/{engineer_id}", response_model=EngineerOut)
async def engineer(engineer_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    ps = await matching.profiles(s, actor.organization_id, parse_uuid(engineer_id))
    if not ps:
        raise NotFound("Engineer", engineer_id)
    return engineer_out(ps[0])


async def _set_skills(s: AsyncSession, employee_id: uuid.UUID, levels: list[SkillLevel]) -> None:
    known = {k.name: k for k in (await s.execute(select(Skill))).scalars()}
    unknown = sorted({lv.skill for lv in levels} - set(known))
    if unknown:
        raise AppError("unknown_skill", f"Unknown skill(s): {', '.join(unknown)}", 422, {"known": sorted(known)})
    await s.execute(delete(EmployeeSkill).where(EmployeeSkill.employee_id == employee_id))
    for lv in {lv.skill: lv for lv in levels}.values():
        s.add(EmployeeSkill(employee_id=employee_id, skill_id=known[lv.skill].id, proficiency=lv.proficiency, certified_until=lv.certified_until))


@router.post("/engineers", response_model=EngineerOut, status_code=201, dependencies=[write_guard()])
async def create_engineer(
    body: EngineerCreate, actor: Actor = Depends(require_role("it_manager")), s: AsyncSession = Depends(get_session, scope="function")
):
    e = Employee(
        organization_id=actor.organization_id,
        name=body.name,
        email=str(body.email),
        role="engineer",
        team=body.team,
        title=body.title,
        department="IT",
        max_concurrent=body.max_concurrent,
        is_simulated=body.is_simulated,
    )
    s.add(e)
    try:
        await s.flush()
    except IntegrityError:
        raise Conflict("An employee with this email already exists in your organization") from None
    await _set_skills(s, e.id, body.skills)
    await s.flush()
    return engineer_out((await matching.profiles(s, actor.organization_id, e.id))[0])


async def _engineer(s: AsyncSession, actor: Actor, engineer_id: str) -> Employee:
    e = await s.get(Employee, parse_uuid(engineer_id))
    same_org(actor, e, "Engineer", engineer_id)
    assert e is not None
    if e.role != "engineer":
        raise NotFound("Engineer", engineer_id)
    return e


@router.patch("/engineers/{engineer_id}/skills", response_model=EngineerOut, dependencies=[write_guard()])
async def update_skills(
    engineer_id: str, body: SkillsUpdate, actor: Actor = Depends(require_role("it_manager")), s: AsyncSession = Depends(get_session, scope="function")
):
    e = await _engineer(s, actor, engineer_id)
    await _set_skills(s, e.id, body.skills)
    await s.flush()
    return engineer_out((await matching.profiles(s, actor.organization_id, e.id))[0])


@router.patch("/engineers/{engineer_id}/availability", response_model=EngineerOut, dependencies=[write_guard()])
async def update_availability(
    engineer_id: str, body: AvailabilityUpdate, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")
):
    e = await _engineer(s, actor, engineer_id)
    if actor.role != "it_manager" and actor.employee_id != e.id:
        raise Forbidden("Only the engineer or an IT manager can change availability")
    e.availability = body.availability
    await s.flush()
    return engineer_out((await matching.profiles(s, actor.organization_id, e.id))[0])
