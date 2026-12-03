"""Ticket CRUD, filtering, validation, auth and error envelopes."""
from .conftest import H, make_ticket


async def test_create_validates_input_with_error_envelope(client):
    r = await client.post("/api/v1/tickets", json={"subject": "  ", "body": "short", "customer_email": "not-an-email"}, headers=H)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error" and err["request_id"]
    assert {d["loc"][-1] for d in err["details"]} >= {"subject", "body", "customer_email"}


async def test_write_endpoints_require_api_key(client):
    body = {"subject": "Hello there", "body": "A body that is long enough", "customer_email": "a@b.example"}
    assert (await client.post("/api/v1/tickets", json=body)).status_code == 401
    assert (await client.post("/api/v1/tickets", json=body, headers={"x-api-key": "wrong"})).json()["error"]["code"] == "unauthorized"
    t = await make_ticket(client)
    assert (await client.post(f"/api/v1/tickets/{t['id']}/runs")).status_code == 401
    assert (await client.get(f"/api/v1/tickets/{t['id']}")).status_code == 200      # reads stay open


async def test_list_filter_search_sort_paginate(client):
    for i in range(5):
        await make_ticket(client, subject=f"Login problem {i}", body="Password reset email never arrives for me")
    await make_ticket(client, subject="Invoice VAT", body="Where do I add our VAT number to invoices?")
    r = (await client.get("/api/v1/tickets", params={"q": "vat"})).json()
    assert r["total"] == 1 and r["items"][0]["subject"] == "Invoice VAT"
    page = (await client.get("/api/v1/tickets", params={"limit": 2, "offset": 2, "sort": "id", "order": "asc"})).json()
    assert page["total"] == 6 and [t["id"] for t in page["items"]] == [3, 4]
    assert (await client.get("/api/v1/tickets", params={"status": "closed"})).json()["total"] == 0
    assert (await client.get("/api/v1/tickets", params={"limit": 500})).status_code == 422


async def test_search_escapes_like_wildcards(client):
    await make_ticket(client, subject="100% broken", body="Everything shows 100% CPU in the dashboard view")
    await make_ticket(client, subject="Other", body="Nothing to see in this particular ticket")
    assert (await client.get("/api/v1/tickets", params={"q": "%"})).json()["total"] == 1


async def test_update_and_audit_trail(client):
    t = await make_ticket(client)
    r = await client.patch(f"/api/v1/tickets/{t['id']}", json={"assignee": "dana", "urgency": "high"}, headers=H)
    assert r.status_code == 200 and r.json()["assignee"] == "dana" and r.json()["urgency"] == "high"
    # closing must go through the approval-gated tool, never a plain PATCH
    assert (await client.patch(f"/api/v1/tickets/{t['id']}", json={"status": "closed"}, headers=H)).status_code == 422
    kinds = [e["kind"] for e in (await client.get(f"/api/v1/tickets/{t['id']}/audit")).json()]
    assert kinds == ["created", "updated"]


async def test_not_found_envelope(client):
    r = await client.get("/api/v1/tickets/999")
    assert r.status_code == 404 and r.json()["error"] == {"code": "not_found", "message": "Ticket 999 not found",
                                                          "request_id": r.headers["x-request-id"], "details": None}
    assert (await client.get("/api/v1/runs/nope")).status_code == 404


async def test_health_and_meta(client):
    h = (await client.get("/api/v1/health")).json()
    assert h["ok"] and h["database"] == "ok" and h["kb_chunks"] > 20
    m = (await client.get("/api/v1/meta")).json()
    assert [n["id"] for n in m["workflow"]][0] == "classify_ticket" and m["write_protected"] is True
