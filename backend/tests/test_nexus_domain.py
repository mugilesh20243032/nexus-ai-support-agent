"""M1: enterprise domain. Identity, organization isolation, ownership, device registry, people and incidents."""

from __future__ import annotations

import uuid

from .conftest import H, who


async def test_identity_required_and_validated(client, org):
    assert (await client.get("/api/v1/devices")).status_code == 401
    assert (await client.get("/api/v1/devices", headers={"x-employee-id": "not-a-uuid"})).status_code == 422
    assert (await client.get("/api/v1/devices", headers={"x-employee-id": str(uuid.uuid4())})).status_code == 401
    me = (await client.get("/api/v1/me", headers=who(org["priya"]))).json()
    assert me["name"] == "Priya Raman" and me["role"] == "employee" and me["organization_name"].startswith("Northwind") and me["is_simulated"]


async def test_identities_list_both_orgs(client, org):
    ids = (await client.get("/api/v1/identities")).json()
    orgs = {i["organization_name"] for i in ids}
    assert orgs == {"Northwind Labs (demo)", "Contoso Test (demo)"} and all(i["is_simulated"] for i in ids)


async def test_employee_sees_only_own_devices_staff_sees_org(client, org):
    mine = (await client.get("/api/v1/devices", headers=who(org["priya"]))).json()
    assert [d["hostname"] for d in mine["items"]] == ["NW-LT-PRIYA"] and mine["items"][0]["simulated"]
    staff = (await client.get("/api/v1/devices", headers=who(org["rachel"]), params={"limit": 50})).json()
    assert staff["total"] == 8 and "CT-LT-LUKAS" not in {d["hostname"] for d in staff["items"]}


async def test_cross_organization_access_is_not_found(client, org):
    nw_device = org["devices"]["NW-LT-PRIYA"]
    r = await client.get(f"/api/v1/devices/{nw_device}", headers=who(org["lukas"]))
    assert r.status_code == 404  # other tenants can't even confirm it exists
    r = await client.get(f"/api/v1/devices/{nw_device}", headers=who(org["mei"]))  # a Contoso engineer either
    assert r.status_code == 404
    r = await client.get(f"/api/v1/devices/{org['devices']['NW-LT-MARCUS']}", headers=who(org["priya"]))
    assert r.status_code == 403  # same org, someone else's device


async def test_register_device_rules(client, org):
    r = await client.post("/api/v1/devices", json={"hostname": "priya-new", "os_type": "windows", "profile": "disk_full"}, headers=who(org["priya"]))
    assert r.status_code == 201 and r.json()["hostname"] == "PRIYA-NEW" and r.json()["owner_id"] == org["priya"]
    dup = await client.post("/api/v1/devices", json={"hostname": "PRIYA-NEW", "os_type": "windows"}, headers=who(org["priya"]))
    assert dup.status_code == 409
    real = await client.post(
        "/api/v1/devices", json={"hostname": "real-one", "os_type": "linux", "environment": "container"}, headers=who(org["priya"])
    )
    assert real.status_code == 403
    other = await client.post(
        "/api/v1/devices", json={"hostname": "for-marcus", "os_type": "linux", "owner_id": org["marcus"]}, headers=who(org["priya"])
    )
    assert other.status_code == 403
    mgr = await client.post(
        "/api/v1/devices", json={"hostname": "for-marcus", "os_type": "linux", "owner_id": org["marcus"]}, headers=who(org["rachel"])
    )
    assert mgr.status_code == 201
    cross = await client.post("/api/v1/devices", json={"hostname": "xx", "os_type": "linux", "owner_id": org["lukas"]}, headers=who(org["rachel"]))
    assert cross.status_code == 404
    bad = await client.post("/api/v1/devices", json={"hostname": "x1", "os_type": "linux", "profile": "nope"}, headers=who(org["priya"]))
    assert bad.status_code == 422
    nokey = await client.post("/api/v1/devices", json={"hostname": "x2", "os_type": "linux"}, headers={"x-employee-id": org["priya"]})
    assert nokey.status_code == 401


async def test_engineers_skills_and_availability(client, org):
    engs = (await client.get("/api/v1/engineers", headers=who(org["rachel"]))).json()
    by = {e["name"]: e for e in engs}
    assert set(by) == {"Daniel Okafor", "Sofia Martins", "Kenji Watanabe", "Grace Liu", "Omar Haddad"}
    vpn = next(s for s in by["Sofia Martins"]["skills"] if s["skill"] == "vpn")
    assert vpn["requires_certification"] and vpn["certified"] is False  # lapsed certification is visible
    r = await client.patch(
        f"/api/v1/engineers/{org['omar']}/skills", json={"skills": [{"skill": "wifi", "proficiency": 4}]}, headers=who(org["priya"])
    )
    assert r.status_code == 403
    r = await client.patch(
        f"/api/v1/engineers/{org['omar']}/skills", json={"skills": [{"skill": "juggling", "proficiency": 4}]}, headers=who(org["rachel"])
    )
    assert r.status_code == 422
    r = await client.patch(
        f"/api/v1/engineers/{org['omar']}/skills", json={"skills": [{"skill": "wifi", "proficiency": 4}]}, headers=who(org["rachel"])
    )
    assert r.status_code == 200 and [s["skill"] for s in r.json()["skills"]] == ["wifi"]
    r = await client.patch(f"/api/v1/engineers/{org['daniel']}/availability", json={"availability": "offline"}, headers=who(org["daniel"]))
    assert r.json()["availability"] == "offline"
    r = await client.patch(f"/api/v1/engineers/{org['daniel']}/availability", json={"availability": "busy"}, headers=who(org["kenji"]))
    assert r.status_code == 403
    r = await client.post(
        "/api/v1/engineers",
        json={"name": "New Person", "email": "new@northwind.example", "team": "network", "skills": [{"skill": "dns", "proficiency": 3}]},
        headers=who(org["rachel"]),
    )
    assert r.status_code == 201 and r.json()["is_simulated"]
    assert (await client.get(f"/api/v1/engineers/{org['mei']}", headers=who(org["rachel"]))).status_code == 404


async def test_incident_create_links_a_ticket_and_is_scoped(client, org):
    r = await client.post(
        "/api/v1/incidents",
        json={"title": "Monitor flickers", "description": "My external monitor flickers all day.", "device_id": org["devices"]["NW-LT-PRIYA"]},
        headers=who(org["priya"]),
    )
    assert r.status_code == 201, r.text
    inc = r.json()
    assert inc["ticket_id"] and inc["status"] == "open" and inc["employee_name"] == "Priya Raman" and inc["sla_due_at"]
    t = (await client.get(f"/api/v1/tickets/{inc['ticket_id']}", headers=H)).json()  # visible in the original inbox too
    assert t["subject"] == "Monitor flickers" and t["customer_email"] == "priya.raman@northwind.example"
    assert (await client.get(f"/api/v1/incidents/{inc['id']}", headers=who(org["marcus"]))).status_code == 404
    assert (await client.get(f"/api/v1/incidents/{inc['id']}", headers=who(org["lukas"]))).status_code == 404
    assert (await client.get(f"/api/v1/incidents/{inc['id']}", headers=who(org["kenji"]))).status_code == 200
    tl = (await client.get(f"/api/v1/incidents/{inc['id']}/timeline", headers=who(org["rachel"]))).json()
    assert any(e["event_type"] == "incident.created" for e in tl) and any(e["event_type"] == "audit.created" for e in tl)
    lst = (await client.get("/api/v1/incidents", headers=who(org["marcus"]))).json()
    assert lst["total"] == 0
    other = await client.post(
        "/api/v1/incidents",
        json={"title": "x" * 5, "description": "someone else's device", "device_id": org["devices"]["NW-LT-MARCUS"]},
        headers=who(org["priya"]),
    )
    assert other.status_code == 403


async def test_evaluation_org_is_separate_and_idempotent(client, org):
    from app.db import session as dbs
    from app.services.nexus_seed import seed_eval_org

    async with dbs.session_scope() as s:
        first = await seed_eval_org(s)
    async with dbs.session_scope() as s:
        again = await seed_eval_org(s)
    assert first == again and first["organization"] and first["employee"] and first["daniel"]
    staff = (await client.get("/api/v1/devices", headers=who(org["rachel"]), params={"limit": 50})).json()
    assert staff["total"] == 8                                     # the demo org is untouched
    engs = (await client.get("/api/v1/engineers", headers=who(first["manager"]))).json()
    assert {e["name"] for e in engs} == {"Daniel Okafor", "Sofia Martins", "Kenji Watanabe", "Grace Liu", "Omar Haddad"}
    sofia_vpn = next(s for e in engs if e["name"] == "Sofia Martins" for s in e["skills"] if s["skill"] == "vpn")
    assert sofia_vpn["certified"] is False                          # same certification rules as the demo
