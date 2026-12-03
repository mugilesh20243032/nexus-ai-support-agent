"""Common API pieces: app factory wiring, pagination models, SSE formatting."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, Generic, TypeVar

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .errors import install_error_handlers
from .logging import RequestIdMiddleware, configure_logging
from .security import BodySizeLimitMiddleware, RateLimitMiddleware

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class PageParams(BaseModel):
    limit: int = Field(25, ge=1, le=200)
    offset: int = Field(0, ge=0)


def page_params(limit: int = Query(25, ge=1, le=200), offset: int = Query(0, ge=0)) -> PageParams:
    return PageParams(limit=limit, offset=offset)


def create_app(settings, *, title: str, version: str = "0.1.0", description: str = "") -> FastAPI:
    """FastAPI app with logging, request IDs, error envelope, CORS, rate limit and body-size limit wired in."""
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title=title, version=version, description=description,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    install_error_handlers(app)
    # added in reverse order of execution: RequestId runs first so every response (even 413/429) carries the id
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_body_bytes)
    app.add_middleware(RateLimitMiddleware, per_minute=settings.rate_limit_per_minute)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["x-request-id"])
    app.add_middleware(RequestIdMiddleware)
    return app


def sse_event(data: Any, event: str | None = None, id: str | int | None = None) -> str:
    lines = []
    if id is not None:
        lines.append(f"id: {id}")
    if event:
        lines.append(f"event: {event}")
    payload = data if isinstance(data, str) else json.dumps(data, default=str)
    lines += [f"data: {line}" for line in payload.splitlines() or [""]]
    return "\n".join(lines) + "\n\n"


async def poll_stream(fetch_after: Callable[[int], Awaitable[list[dict]]], is_done: Callable[[], Awaitable[bool]],
                      *, start_after: int = 0, interval_s: float = 0.5, max_seconds: float = 900,
                      heartbeat_s: float = 15) -> AsyncIterator[str]:
    """Stream persisted events (rows with an integer `seq`) as SSE until the run is finished.

    Events are read from the database, so the stream shows real backend progress and can resume after a reconnect
    (Last-Event-ID -> start_after)."""
    last, waited, since_beat = start_after, 0.0, 0.0
    while waited < max_seconds:
        rows = await fetch_after(last)
        for r in rows:
            last = r["seq"]
            yield sse_event(r, event=r.get("type", "message"), id=last)
        if not rows and await is_done():
            yield sse_event({"done": True}, event="done")
            return
        if not rows and since_beat >= heartbeat_s:
            yield ": keep-alive\n\n"
            since_beat = 0.0
        await asyncio.sleep(interval_s)
        waited += interval_s
        since_beat += interval_s
    yield sse_event({"done": False, "reason": "stream timeout; reconnect to continue"}, event="timeout")
