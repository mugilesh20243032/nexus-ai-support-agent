"""Langfuse tracing that degrades to a no-op. Never let tracing break a request."""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any

from .logging import get_logger

log = get_logger("tracing")


def tracing_enabled() -> bool:
    return all(os.getenv(k) for k in ("LANGFUSE_HOST", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"))


def _client():
    if not tracing_enabled():
        return None
    try:
        from langfuse import get_client
        return get_client()
    except Exception as e:  # pragma: no cover - optional dependency/misconfig
        log.warning("langfuse_unavailable", error_type=type(e).__name__)
        return None


def public_url(url: str | None) -> str | None:
    """The SDK talks to LANGFUSE_HOST (a container name inside Docker); links shown to people must use the browser-facing
    address. LANGFUSE_PUBLIC_URL (e.g. http://localhost:3100) rewrites the host part when set."""
    host, public = os.getenv("LANGFUSE_HOST"), os.getenv("LANGFUSE_PUBLIC_URL")
    if url and host and public and url.startswith(host.rstrip("/")):
        return public.rstrip("/") + url[len(host.rstrip("/")):]
    return url


class _Gen:
    def __init__(self, obs: Any | None):
        self.obs = obs

    def finish(self, output: Any = None, usage: Any = None) -> None:
        if self.obs is None:
            return
        try:
            details = {"input": usage.prompt_tokens, "output": usage.completion_tokens} if usage else None
            self.obs.update(output=output, usage_details=details)
        except Exception:
            pass

    def fail(self, message: str) -> None:
        if self.obs is None:
            return
        try:
            self.obs.update(level="ERROR", status_message=message)
        except Exception:
            pass


@contextmanager
def traced_generation(name: str, model: str, input: Any):
    """Wrap one LLM call as a Langfuse generation (nested under the current graph-node span when there is one)."""
    lf = _client()
    if lf is None:
        yield _Gen(None)
        return
    try:
        cm = lf.start_as_current_observation(as_type="generation", name=name, model=model, input=input)
    except Exception as e:  # API drift must not break the app
        log.warning("langfuse_generation_failed", error_type=type(e).__name__)
        yield _Gen(None)
        return
    with cm as obs:
        yield _Gen(obs)


@contextmanager
def run_span(name: str, *, input: Any = None, metadata: dict | None = None):
    """Top-level span for one agent run. Yields (trace_id | None, trace_url | None); LLM generations and LangGraph
    callback spans created inside it nest under the same trace."""
    lf = _client()
    if lf is None:
        yield None, None
        return
    try:
        cm = lf.start_as_current_observation(as_type="agent", name=name, input=input, metadata=metadata)
    except Exception as e:
        log.warning("langfuse_span_failed", error_type=type(e).__name__)
        yield None, None
        return
    with cm:
        tid = None
        url = None
        try:
            tid = lf.get_current_trace_id()
            url = public_url(lf.get_trace_url(trace_id=tid)) if tid else None
        except Exception:
            pass
        yield tid, url


def trace_url(trace_id: str | None) -> str | None:
    lf = _client()
    if lf is None or not trace_id:
        return None
    try:
        return public_url(lf.get_trace_url(trace_id=trace_id))
    except Exception:
        return None


def graph_callbacks(run_id: str | None = None, tags: list[str] | None = None) -> list:
    """LangChain/LangGraph callback handlers for a graph invocation (empty when tracing is off)."""
    if _client() is None:
        return []
    try:
        from langfuse.langchain import CallbackHandler
        return [CallbackHandler()]
    except Exception as e:  # pragma: no cover
        log.warning("langfuse_callback_unavailable", error_type=type(e).__name__)
        return []


def current_trace_id() -> str | None:
    lf = _client()
    if lf is None:
        return None
    try:
        return lf.get_current_trace_id()
    except Exception:
        return None


def flush() -> None:
    lf = _client()
    if lf is not None:
        try:
            lf.flush()
        except Exception:
            pass
