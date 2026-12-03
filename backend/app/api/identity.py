"""Who is calling, and what they may see.

There is no SSO yet (see README). The caller names the employee they act as in `X-Employee-Id`; the server loads that
employee and derives organization and role from the database, never from the request. Every NEXUS query is then filtered by
that organization, and employees only see their own devices, conversations and incidents. Engineers and IT managers see their
organization. This is a development identity: a real deployment puts an identity provider in front of it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.nexus_models import Device, Employee
from ..db.session import get_session
from ..shared.errors import AppError, Forbidden, NotFound

STAFF = ("engineer", "it_manager")


@dataclass(frozen=True)
class Actor:
    employee_id: uuid.UUID
    organization_id: uuid.UUID
    role: str
    name: str
    email: str

    @property
    def is_staff(self) -> bool:
        return self.role in STAFF

    @property
    def label(self) -> str:
        return f"{self.role}:{self.name}"


def parse_uuid(value: str | None, what: str = "id") -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        raise AppError("invalid_id", f"{what} must be a UUID", 422) from None


async def load_actor(s: AsyncSession, employee_id: str | None) -> Actor:
    if not employee_id:
        raise AppError("unauthenticated", "Missing X-Employee-Id header (the employee you are acting as)", 401)
    e = await s.get(Employee, parse_uuid(employee_id, "X-Employee-Id"))
    if e is None or e.status != "active":
        raise AppError("unauthenticated", "Unknown or inactive employee", 401)
    return Actor(e.id, e.organization_id, e.role, e.name, e.email)


async def current_actor(x_employee_id: str | None = Header(default=None), s: AsyncSession = Depends(get_session, scope="function")) -> Actor:
    return await load_actor(s, x_employee_id)


async def stream_actor(x_employee_id: str | None = Header(default=None), as_employee: str | None = None) -> Actor:
    """SSE endpoints: browsers' EventSource cannot send headers, so the identity may also come as ?as_employee=<id>.
    Same checks as the header; the session is closed before the long-lived stream starts."""
    from ..db.session import session_scope

    async with session_scope() as s:
        return await load_actor(s, x_employee_id or as_employee)


def require_role(*roles: str):
    async def dep(actor: Actor = Depends(current_actor)) -> Actor:
        if actor.role not in roles:
            raise Forbidden(f"This needs one of the roles: {', '.join(roles)}")
        return actor

    return dep


def same_org(actor: Actor, row: Any, what: str, ident: Any) -> None:
    """Rows from another organization are reported as not found, so ids from other tenants can't be probed."""
    if row is None or getattr(row, "organization_id", None) != actor.organization_id:
        raise NotFound(what, ident)


async def authorized_device(s: AsyncSession, actor: Actor, device_id: Any, *, for_update: bool = False) -> Device:
    d = await s.get(Device, parse_uuid(device_id, "device_id"), with_for_update=for_update)
    same_org(actor, d, "Device", device_id)
    assert d is not None
    if not actor.is_staff and d.owner_id != actor.employee_id:
        raise Forbidden("This device is not assigned to you")
    return d
