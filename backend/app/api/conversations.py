from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AgentRun
from ..db.nexus_models import ChatMessage, Conversation, Incident
from ..db.session import get_session, session_scope
from ..schemas.nexus import ConversationCreate, ConversationOut, MessageCreate, MessageOut
from ..services import events
from ..shared.api import Page, PageParams, page_params, poll_stream
from ..shared.errors import Conflict, Forbidden, NotFound
from .deps import write_guard
from .identity import Actor, authorized_device, current_actor, parse_uuid, stream_actor

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


async def _conversation(s: AsyncSession, actor: Actor, conversation_id: str, *, write: bool = False) -> Conversation:
    c = await s.get(Conversation, parse_uuid(conversation_id, "conversation_id"))
    if c is None or c.organization_id != actor.organization_id:
        raise NotFound("Conversation", conversation_id)
    if c.employee_id != actor.employee_id and (write or not actor.is_staff):
        raise Forbidden("This conversation belongs to another employee")
    return c


async def _out(s: AsyncSession, c: Conversation) -> ConversationOut:
    o = ConversationOut.model_validate(c)
    if c.incident_id:
        inc = await s.get(Incident, c.incident_id)
        if inc and inc.run_id:
            run = await s.get(AgentRun, inc.run_id)
            o.run_id, o.run_status = inc.run_id, run.status if run else None
    return o


async def _post(request: Request, actor: Actor, conv_id: uuid.UUID, content: str, device_id: uuid.UUID | None, idem: str | None) -> dict:
    """Store the employee's message, then start (or explain why we don't start) a workflow run."""
    async with session_scope() as s:
        if idem:
            dup = (
                (
                    await s.execute(
                        select(ChatMessage).where(
                            ChatMessage.conversation_id == conv_id, ChatMessage.meta["idempotency_key"].as_string() == idem[:80]
                        )
                    )
                )
                .scalars()
                .first()
            )
            if dup:  # replayed request: same answer, no second run
                return {"message": MessageOut.model_validate(dup).model_dump(mode="json"), "run_id": dup.meta.get("run_id"), "replayed": True}
        if device_id:
            await authorized_device(s, actor, device_id)
        m = ChatMessage(conversation_id=conv_id, sender="employee", content=content, meta={"idempotency_key": idem[:80]} if idem else {})
        s.add(m)
        await s.flush()
        await events.emit(
            s, actor.organization_id, "conversation.message.received", {"text": content[:300], "by": actor.name}, conversation_id=conv_id
        )
        mid = m.id
    run_id, note = None, None
    try:
        run_id = await request.app.state.nexus.start_for_message(conv_id, content, device_id)
    except Conflict as e:
        note = e.message
        async with session_scope() as s:
            s.add(
                ChatMessage(
                    conversation_id=conv_id, sender="assistant", content=f"{note}. I've added your message to the incident.", meta={"kind": "notice"}
                )
            )
    async with session_scope() as s:
        m2 = await s.get(ChatMessage, mid)
        assert m2 is not None
        m2.meta = {**(m2.meta or {}), "run_id": run_id}
        return {"message": MessageOut.model_validate(m2).model_dump(mode="json"), "run_id": run_id, "note": note, "replayed": False}


@router.post("", response_model=ConversationOut, status_code=201, dependencies=[write_guard()])
async def start_conversation(
    body: ConversationCreate,
    request: Request,
    actor: Actor = Depends(current_actor),
    s: AsyncSession = Depends(get_session, scope="function"),
    idempotency_key: str | None = Header(default=None),
):
    if body.device_id:
        await authorized_device(s, actor, body.device_id)
    c = Conversation(organization_id=actor.organization_id, employee_id=actor.employee_id, device_id=body.device_id)
    s.add(c)
    await s.flush()
    await s.commit()
    if body.message:
        await _post(request, actor, c.id, body.message.strip(), body.device_id, idempotency_key)
    await s.refresh(c)
    return await _out(s, c)


@router.get("", response_model=Page[ConversationOut])
async def list_conversations(
    page: PageParams = Depends(page_params),
    actor: Actor = Depends(current_actor),
    s: AsyncSession = Depends(get_session, scope="function"),
    all: bool = False,
):
    stmt = select(Conversation).where(Conversation.organization_id == actor.organization_id)
    if not (all and actor.is_staff):
        stmt = stmt.where(Conversation.employee_id == actor.employee_id)
    total = (await s.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await s.execute(stmt.order_by(Conversation.updated_at.desc()).limit(page.limit).offset(page.offset))).scalars()
    return Page[ConversationOut](items=[await _out(s, c) for c in rows], total=total, limit=page.limit, offset=page.offset)


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(conversation_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function")):
    return await _out(s, await _conversation(s, actor, conversation_id))


@router.post("/{conversation_id}/messages", status_code=202, dependencies=[write_guard()])
async def send_message(
    conversation_id: str,
    body: MessageCreate,
    request: Request,
    actor: Actor = Depends(current_actor),
    idempotency_key: str | None = Header(default=None),
):
    async with session_scope() as s:
        c = await _conversation(s, actor, conversation_id, write=True)
        cid = c.id
    return await _post(request, actor, cid, body.content, body.device_id, idempotency_key)


@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def messages(
    conversation_id: str, actor: Actor = Depends(current_actor), s: AsyncSession = Depends(get_session, scope="function"), after: int = Query(0, ge=0)
):
    c = await _conversation(s, actor, conversation_id)
    rows = (
        await s.execute(select(ChatMessage).where(ChatMessage.conversation_id == c.id, ChatMessage.id > after).order_by(ChatMessage.id).limit(500))
    ).scalars()
    return [MessageOut.model_validate(m) for m in rows]


@router.get(
    "/{conversation_id}/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Live agent progress for this conversation"}},
)
async def conversation_events(
    conversation_id: str,
    actor: Actor = Depends(stream_actor),
    after: int = Query(0, ge=0),
    follow: bool = Query(True, description="false: send what is stored so far, then close (no live tail)"),
    last_event_id: str | None = Header(default=None),
):
    async with session_scope() as s:
        c = await _conversation(s, actor, conversation_id)
        cid, org = c.id, c.organization_id
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def fetch(a: int):
        async with session_scope() as s:
            return await events.events_after(s, org, a, conversation_id=cid)

    async def drained() -> bool:  # live streams never finish; clients reconnect with Last-Event-ID
        return not follow

    return StreamingResponse(
        poll_stream(fetch, drained, start_after=start, max_seconds=600),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
