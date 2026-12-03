from __future__ import annotations

import hmac

from fastapi import Depends, Header, Request

from ..agents.runner import RunManager
from ..shared.errors import AppError


def runner(request: Request) -> RunManager:
    return request.app.state.runner


async def _check_api_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    """X-API-Key on every mutating endpoint, checked against the running app's settings. The web container's nginx adds the
    header server-side, so the key never reaches the browser. When no key is configured (local dev) the check is off."""
    s = request.app.state.settings
    expected = s.api_key.get_secret_value() if s.api_key else None
    if expected is None:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise AppError("unauthorized", "Missing or invalid X-API-Key header", 401)


def write_guard():
    return Depends(_check_api_key)
