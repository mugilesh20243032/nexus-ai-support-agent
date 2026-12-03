"""One error envelope for every API: {"error": {"code", "message", "request_id", "details"}}. Never leaks tracebacks."""
from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .logging import get_logger, get_request_id

log = get_logger("errors")


class AppError(Exception):
    """Expected, client-visible failure. `message` must be safe to show to users (no secrets, no SQL, no paths)."""

    def __init__(self, code: str, message: str, status: int = 400, details: Any = None):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


class NotFound(AppError):
    def __init__(self, what: str, ident: Any):
        super().__init__("not_found", f"{what} {ident} not found", 404)


class Conflict(AppError):
    def __init__(self, message: str, details: Any = None):
        super().__init__("conflict", message, 409, details)


class Forbidden(AppError):
    def __init__(self, message: str = "Not allowed"):
        super().__init__("forbidden", message, 403)


def envelope(code: str, message: str, details: Any = None) -> dict:
    return {"error": {"code": code, "message": message, "request_id": get_request_id(), "details": details}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse(envelope(exc.code, exc.message, exc.details), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        details = [{"loc": [str(p) for p in e.get("loc", ())], "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
        return JSONResponse(envelope("validation_error", "Request validation failed", details), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed", 401: "unauthorized", 403: "forbidden",
                413: "payload_too_large", 429: "rate_limited"}.get(exc.status_code, "http_error")
        msg = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return JSONResponse(envelope(code, msg), status_code=exc.status_code, headers=getattr(exc, "headers", None))

    # Unhandled exceptions are turned into the 500 envelope by logging.RequestIdMiddleware (keeps the request id).
