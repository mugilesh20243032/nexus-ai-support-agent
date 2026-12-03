"""Structured JSON logging with a per-request ID that flows into every log line and the error envelope."""
from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from contextvars import ContextVar
from typing import Any

import structlog

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


def get_request_id() -> str:
    return request_id_var.get()


def _add_request_id(_, __, event_dict):
    event_dict.setdefault("request_id", request_id_var.get())
    return event_dict


def configure_logging(level: str = "INFO", json: bool = True) -> None:
    processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        _add_request_id,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer(),
    ]
    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level.upper())),
        logger_factory=structlog.PrintLoggerFactory(sys.stdout),
        cache_logger_on_first_use=True,
    )
    logging.basicConfig(level=level.upper(), stream=sys.stdout, format="%(message)s")
    # uvicorn's own access log is replaced by RequestIdMiddleware's structured line
    logging.getLogger("uvicorn.access").disabled = True


def get_logger(name: str | None = None):
    return structlog.get_logger(name)


class RequestIdMiddleware:
    """Pure ASGI middleware: accepts/creates X-Request-ID, echoes it back, logs one line per request."""

    def __init__(self, app, header: str = "x-request-id"):
        self.app = app
        self.header = header.encode()
        self.log = get_logger("http")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        incoming = dict(scope.get("headers") or []).get(self.header, b"").decode()[:64]
        rid = incoming if incoming and all(c.isalnum() or c in "-_" for c in incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = {"code": 500, "started": False}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"], status["started"] = message["status"], True
                message.setdefault("headers", []).append((self.header, rid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            # Handled here, not in a FastAPI exception handler: Starlette's ServerErrorMiddleware sits outside every
            # user middleware, so a 500 built there would lose the request id. Never leak exception details.
            self.log.exception("unhandled_error", error_type=type(exc).__name__, path=scope.get("path"))
            if status["started"]:
                raise
            body = json.dumps({"error": {"code": "internal_error",
                                         "message": "Something went wrong. Use the request id when reporting this.",
                                         "request_id": rid, "details": None}}).encode()
            await send_wrapper({"type": "http.response.start", "status": 500,
                                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send_wrapper({"type": "http.response.body", "body": body})
        finally:
            path = scope.get("path", "")
            if not path.endswith("/health"):
                self.log.info("request", method=scope.get("method"), path=path, status=status["code"],
                              duration_ms=round((time.perf_counter() - start) * 1000, 1))
            request_id_var.reset(token)
