from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.runner import RunManager
from ..db.models import AgentRun, Approval, OutboxMessage, Ticket, TicketEvent
from ..db.session import get_session
from ..schemas.api import OutboxOut, RunOut, Stats, TicketCreate, TicketEventOut, TicketOut, TicketUpdate
from ..services import audit
from ..shared.api import Page, PageParams, page_params
from ..shared.errors import NotFound
from .deps import runner, write_guard

router = APIRouter(prefix="/api/v1", tags=["tickets"])

SORTABLE = {"created_at": Ticket.created_at, "updated_at": Ticket.updated_at, "urgency": Ticket.urgency, "id": Ticket.id,
            "status": Ticket.status}


async def _with_latest_run(s: AsyncSession, tickets: list[Ticket]) -> list[TicketOut]:
    if not tickets:
        return []
    ids = [t.id for t in tickets]
    sub = (select(AgentRun.ticket_id, func.max(AgentRun.created_at).label("mx")).where(AgentRun.ticket_id.in_(ids))
           .group_by(AgentRun.ticket_id).subquery())
    rows = (await s.execute(select(AgentRun.ticket_id, AgentRun.id, AgentRun.status)
                            .join(sub, (AgentRun.ticket_id == sub.c.ticket_id) & (AgentRun.created_at == sub.c.mx)))).all()
    latest = {r[0]: (r[1], r[2]) for r in rows}
    out = []
    for t in tickets:
        o = TicketOut.model_validate(t)
        if t.id in latest:
            o.latest_run_id, o.latest_run_status = latest[t.id]
        out.append(o)
    return out


@router.get("/tickets", response_model=Page[TicketOut])
async def list_tickets(page: PageParams = Depends(page_params), s: AsyncSession = Depends(get_session, scope="function"),
                       status: str | None = None, category: str | None = None, urgency: str | None = None,
                       q: str | None = Query(None, max_length=100), sort: str = "created_at",
                       order: Literal["asc", "desc"] = "desc"):
    stmt = select(Ticket)
    if status:
        stmt = stmt.where(Ticket.status.in_(status.split(",")))
    if category:
        stmt = stmt.where(Ticket.category.in_(category.split(",")))
    if urgency:
        stmt = stmt.where(Ticket.urgency.in_(urgency.split(",")))
    if q:
        like = f"%{q.replace('%', r'\%').replace('_', r'\_')}%"
        stmt = stmt.where(or_(Ticket.subject.ilike(like), Ticket.body.ilike(like), Ticket.customer_email.ilike(like)))
    total = (await s.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    col = SORTABLE.get(sort, Ticket.created_at)
    stmt = stmt.order_by(col.asc() if order == "asc" else col.desc(), Ticket.id.desc()).limit(page.limit).offset(page.offset)
    items = list((await s.execute(stmt)).scalars())
    return Page[TicketOut](items=await _with_latest_run(s, items), total=total, limit=page.limit, offset=page.offset)


@router.post("/tickets", response_model=TicketOut, status_code=201, dependencies=[write_guard()])
async def create_ticket(body: TicketCreate, s: AsyncSession = Depends(get_session, scope="function")):
    t = Ticket(**body.model_dump())
    s.add(t)
    await s.flush()
    await audit.record(s, t.id, "created", "user", {"channel": t.channel})
    await s.refresh(t)
    return TicketOut.model_validate(t)


@router.get("/tickets/{ticket_id}", response_model=TicketOut)
async def get_ticket(ticket_id: int, s: AsyncSession = Depends(get_session, scope="function")):
    t = await s.get(Ticket, ticket_id)
    if t is None:
        raise NotFound("Ticket", ticket_id)
    return (await _with_latest_run(s, [t]))[0]


@router.patch("/tickets/{ticket_id}", response_model=TicketOut, dependencies=[write_guard()])
async def update_ticket(ticket_id: int, body: TicketUpdate, s: AsyncSession = Depends(get_session, scope="function")):
    t = await s.get(Ticket, ticket_id, with_for_update=True)
    if t is None:
        raise NotFound("Ticket", ticket_id)
    changes = body.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(t, k, v)
    await audit.record(s, ticket_id, "updated", "user", changes)
    await s.flush()
    await s.refresh(t)
    return (await _with_latest_run(s, [t]))[0]


@router.get("/tickets/{ticket_id}/audit", response_model=list[TicketEventOut])
async def ticket_audit(ticket_id: int, s: AsyncSession = Depends(get_session, scope="function")):
    if await s.get(Ticket, ticket_id) is None:
        raise NotFound("Ticket", ticket_id)
    rows = (await s.execute(select(TicketEvent).where(TicketEvent.ticket_id == ticket_id).order_by(TicketEvent.id))).scalars()
    return [TicketEventOut.model_validate(r) for r in rows]


@router.get("/tickets/{ticket_id}/outbox", response_model=list[OutboxOut])
async def ticket_outbox(ticket_id: int, s: AsyncSession = Depends(get_session, scope="function")):
    rows = (await s.execute(select(OutboxMessage).where(OutboxMessage.ticket_id == ticket_id).order_by(OutboxMessage.id))).scalars()
    return [OutboxOut.model_validate(r) for r in rows]


@router.post("/tickets/{ticket_id}/runs", status_code=202, dependencies=[write_guard()])
async def start_run(ticket_id: int, rm: RunManager = Depends(runner)):
    return {"run_id": await rm.start(ticket_id)}


@router.get("/tickets/{ticket_id}/runs", response_model=list[RunOut])
async def ticket_runs(ticket_id: int, s: AsyncSession = Depends(get_session, scope="function")):
    rows = (await s.execute(select(AgentRun).where(AgentRun.ticket_id == ticket_id).order_by(AgentRun.created_at.desc()))).scalars()
    return [RunOut.model_validate(r) for r in rows]


@router.get("/stats", response_model=Stats)
async def stats(s: AsyncSession = Depends(get_session, scope="function")):
    async def grouped(col, model=Ticket):
        return {k or "unclassified": v for k, v in (await s.execute(select(col, func.count()).select_from(model).group_by(col))).all()}

    by_status = await grouped(Ticket.status)
    by_urgency_open = {k or "unclassified": v for k, v in (await s.execute(
        select(Ticket.urgency, func.count()).where(Ticket.status.notin_(("closed", "resolved"))).group_by(Ticket.urgency))).all()}
    pending = (await s.execute(select(func.count()).select_from(Approval).where(Approval.status == "pending"))).scalar_one()
    open_n = sum(v for k, v in by_status.items() if k not in ("closed", "resolved"))
    return Stats(open_tickets=open_n, urgent_tickets=by_urgency_open.get("high", 0) + by_urgency_open.get("critical", 0),
                 pending_approvals=pending, escalated=by_status.get("escalated", 0),
                 resolved=by_status.get("resolved", 0) + by_status.get("closed", 0), by_status=by_status,
                 by_category=await grouped(Ticket.category), by_urgency=await grouped(Ticket.urgency),
                 runs_by_status=await grouped(AgentRun.status, AgentRun))
