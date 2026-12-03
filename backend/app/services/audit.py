from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import RunEvent, TicketEvent


async def record(s: AsyncSession, ticket_id: int, kind: str, actor: str, data: dict[str, Any] | None = None,
                 run_id: str | None = None) -> None:
    s.add(TicketEvent(ticket_id=ticket_id, kind=kind, actor=actor, data=data or {}, run_id=run_id))


async def run_event(s: AsyncSession, run_id: str, type: str, node: str | None = None, status: str | None = None,
                    **data: Any) -> None:
    s.add(RunEvent(run_id=run_id, type=type, node=node, status=status, data=data))


async def events_after(s: AsyncSession, run_id: str, after: int, limit: int = 200) -> list[dict]:
    rows = (await s.execute(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.seq > after)
                            .order_by(RunEvent.seq).limit(limit))).scalars().all()
    return [{"seq": r.seq, "type": r.type, "node": r.node, "status": r.status, "at": r.created_at.isoformat(), **r.data}
            for r in rows]
