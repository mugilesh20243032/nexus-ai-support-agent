"""Synthetic demo organizations for NEXUS. Every person here is invented and flagged is_simulated; every device except the
optional host-probe and container entries is a simulated device. A second organization exists to prove tenant isolation.

  python -m app.services.nexus_seed        (also runs on API start when NEXUS_DEMO_SEED=true and no organization exists)
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.nexus_models import Device, Employee, EmployeeSkill, Organization, Skill
from ..device_gateway import simulator

SKILLS = [
    ("networking", "network", False),
    ("vpn", "network", True),
    ("dns", "network", False),
    ("wifi", "network", False),
    ("desktop_support", "endpoint", False),
    ("application_support", "endpoint", False),
    ("patch_management", "endpoint", True),
    ("endpoint_security", "security", True),
    ("incident_response", "security", True),
]

ORG_SETTINGS = {"autonomous_r1": True, "approval_ttl_minutes": 30, "accept_sla_minutes": 15, "simulation_mode": "automatic"}


# The engineer roster (name, team, title, availability, capacity, [(skill, proficiency, certification days from today)])
ENGINEERS: list[tuple[str, str, str, str, int, list[tuple[str, int, int | None]]]] = [
    (
        "Daniel Okafor",
        "network",
        "Senior Network Engineer",
        "available",
        3,
        [("networking", 5, None), ("vpn", 5, 300), ("dns", 4, None), ("wifi", 3, None)],
    ),
    (
        "Sofia Martins",
        "network",
        "Network Engineer",
        "available",
        3,
        [("networking", 4, None), ("vpn", 4, -20), ("wifi", 5, None), ("dns", 3, None)],
    ),  # VPN certification lapsed
    (
        "Kenji Watanabe",
        "endpoint",
        "Endpoint Engineer",
        "available",
        4,
        [("desktop_support", 5, None), ("application_support", 4, None), ("patch_management", 4, 200)],
    ),
    ("Grace Liu", "security", "Security Analyst", "available", 2, [("endpoint_security", 5, 365), ("incident_response", 4, 365)]),
    (
        "Omar Haddad",
        "service_desk",
        "Service Desk Engineer",
        "busy",
        5,
        [("desktop_support", 3, None), ("application_support", 3, None), ("networking", 2, None)],
    ),
]


def _cert(days: int | None) -> date | None:
    return None if days is None else date.today() + timedelta(days=days)


async def ensure_skills(s: AsyncSession) -> dict[str, Skill]:
    have = {k.name: k for k in (await s.execute(select(Skill))).scalars()}
    for name, cat, cert in SKILLS:
        if name not in have:
            have[name] = Skill(name=name, category=cat, requires_certification=cert)
            s.add(have[name])
    await s.flush()
    return have


async def seed(s: AsyncSession, *, with_real_devices: bool = True) -> dict[str, str]:
    if (await s.execute(select(func.count()).select_from(Organization))).scalar_one():
        return {}
    skills = await ensure_skills(s)
    org = Organization(name="Northwind Labs (demo)", slug="northwind", settings=dict(ORG_SETTINGS))
    other = Organization(name="Contoso Test (demo)", slug="contoso", settings=dict(ORG_SETTINGS))
    s.add_all([org, other])
    await s.flush()

    def person(o, name, email, role="employee", **kw) -> Employee:
        e = Employee(organization_id=o.id, name=name, email=email, role=role, is_simulated=True, **kw)
        s.add(e)
        return e

    staff = person(
        org, "Rachel Adams", "rachel.adams@northwind.example", "it_manager", department="IT", team="service_desk", title="IT Operations Manager"
    )
    employees = {
        "priya": person(org, "Priya Raman", "priya.raman@northwind.example", department="Finance", title="Financial Analyst"),
        "marcus": person(org, "Marcus Lee", "marcus.lee@northwind.example", department="Sales", title="Account Executive"),
        "aisha": person(org, "Aisha Khan", "aisha.khan@northwind.example", department="Engineering", title="Data Engineer"),
        "tom": person(org, "Tom Becker", "tom.becker@northwind.example", department="Marketing", title="Designer"),
        "elena": person(org, "Elena Rossi", "elena.rossi@northwind.example", department="HR", title="HR Partner"),
    }
    for name, team, title, avail, cap, sk in ENGINEERS:
        e = person(
            org,
            name,
            f"{name.split()[0].lower()}.{name.split()[1].lower()}@northwind.example",
            "engineer",
            department="IT",
            team=team,
            title=title,
            availability=avail,
            max_concurrent=cap,
        )
        await s.flush()
        for sname, lvl, days in sk:
            s.add(EmployeeSkill(employee_id=e.id, skill_id=skills[sname].id, proficiency=lvl, certified_until=_cert(days)))

    c_emp = person(other, "Lukas Brandt", "lukas.brandt@contoso.example", department="Ops")
    c_eng = person(other, "Mei Chen", "mei.chen@contoso.example", "engineer", team="network", title="Network Engineer")
    await s.flush()
    s.add(EmployeeSkill(employee_id=c_eng.id, skill_id=skills["vpn"].id, proficiency=5, certified_until=_cert(300)))
    s.add(EmployeeSkill(employee_id=c_eng.id, skill_id=skills["networking"].id, proficiency=5))

    def device(o, owner, hostname, os_type, os_version, model, profile):
        d = Device(
            organization_id=o.id,
            owner_id=owner.id,
            hostname=hostname,
            os_type=os_type,
            os_version=os_version,
            model=model,
            environment="simulated",
            state=simulator.new_state(os_type, profile),
            status="offline" if profile == "offline" else "online",
        )
        s.add(d)
        return d

    device(org, employees["priya"], "NW-LT-PRIYA", "windows", "Windows 11 Enterprise 24H2", "ThinkPad T14 Gen 5", "demo_slow_vpn")
    device(org, employees["marcus"], "NW-LT-MARCUS", "windows", "Windows 11 Enterprise 24H2", "Latitude 7450", "disk_full")
    device(org, employees["aisha"], "NW-WS-AISHA", "linux", "Ubuntu 24.04 LTS", "Precision 3680", "dns_broken")
    device(org, employees["tom"], "NW-LT-TOM", "windows", "Windows 11 Pro 23H2", "Surface Laptop 6", "printer_service")
    device(org, employees["elena"], "NW-LT-ELENA", "windows", "Windows 11 Enterprise 24H2", "EliteBook 840", "healthy")
    device(org, employees["elena"], "NW-TB-ELENA", "windows", "Windows 11 Enterprise 24H2", "Surface Go 4", "offline")
    device(other, c_emp, "CT-LT-LUKAS", "windows", "Windows 11 Enterprise 24H2", "ThinkPad X1", "vpn_cert")
    if with_real_devices:
        # real, read-only: this computer through the optional host probe, and the API container itself
        s.add(
            Device(
                organization_id=org.id,
                owner_id=staff.id,
                hostname="THIS-COMPUTER",
                os_type="windows",
                os_version=None,
                model="Host probe (real, read-only)",
                environment="host_probe",
                status="online",
                state={},
            )
        )
        s.add(
            Device(
                organization_id=org.id,
                owner_id=staff.id,
                hostname="NEXUS-API-CONTAINER",
                os_type="linux",
                os_version=None,
                model="Docker container (real, read-only)",
                environment="container",
                status="online",
                state={},
            )
        )
    await s.flush()
    return {"organization": str(org.id), "manager": str(staff.id), **{k: str(v.id) for k, v in employees.items()}}


EVAL_SLUG = "fabrikam-eval"


async def seed_eval_org(s: AsyncSession) -> dict[str, str]:
    """A separate synthetic organization for evals/run_nexus_eval.py, so evaluation incidents never mix with the demo.
    Same engineer roster and certifications as Northwind; capacity is raised so 150 escalations stay matchable (the
    matching filters, certification rules and score are unchanged). Idempotent: returns the existing ids when present."""
    org = (await s.execute(select(Organization).where(Organization.slug == EVAL_SLUG))).scalars().first()
    if org is None:
        skills = await ensure_skills(s)
        org = Organization(name="Fabrikam Evaluation (synthetic)", slug=EVAL_SLUG, settings=dict(ORG_SETTINGS))
        s.add(org)
        await s.flush()
        s.add(Employee(organization_id=org.id, name="Eval Manager", email="manager@fabrikam-eval.example", role="it_manager", is_simulated=True,
                       department="IT", team="service_desk"))
        s.add(Employee(organization_id=org.id, name="Eval Employee", email="employee@fabrikam-eval.example", is_simulated=True, department="Ops"))
        for name, team, title, avail, _cap, sk in ENGINEERS:
            e = Employee(organization_id=org.id, name=name, email=f"{name.split()[0].lower()}@fabrikam-eval.example", role="engineer",
                         is_simulated=True, department="IT", team=team, title=title, availability=avail, max_concurrent=200)
            s.add(e)
            await s.flush()
            for sname, lvl, days in sk:
                s.add(EmployeeSkill(employee_id=e.id, skill_id=skills[sname].id, proficiency=lvl, certified_until=_cert(days)))
        await s.flush()
    people = (await s.execute(select(Employee).where(Employee.organization_id == org.id))).scalars().all()
    return {"organization": str(org.id), **{e.email.split("@")[0]: str(e.id) for e in people}}


async def main() -> None:
    import json
    import sys

    from ..config import get_settings
    from ..db.session import dispose, init_engine, session_scope

    init_engine(get_settings().database_url.get_secret_value(), pool_size=2)
    async with session_scope() as s:
        if "--eval-org" in sys.argv:
            print(json.dumps(await seed_eval_org(s)))
        else:
            out = await seed(s)
            print("seeded NEXUS demo organizations" if out else "organizations already present: skipping")
    await dispose()


if __name__ == "__main__":
    asyncio.run(main())
