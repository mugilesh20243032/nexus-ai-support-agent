"""Provider-agnostic structured LLM calls (LiteLLM), with schema-constrained output and bounded validation retries.

Every call returns validated Pydantic output plus usage/latency, and is traced to Langfuse when tracing is configured.
Tests use FakeLLM, so no test depends on a running model.
"""
from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Generic, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from .errors import AppError
from .logging import get_logger
from .tracing import traced_generation

T = TypeVar("T", bound=BaseModel)
log = get_logger("llm")


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class LLMResult(Generic[T]):
    output: T
    model: str
    usage: Usage = field(default_factory=Usage)
    latency_ms: float = 0.0
    attempts: int = 1


class LLMError(AppError):
    """Model unreachable, timed out, or never produced schema-valid output. Safe to show; carries no prompt content."""

    def __init__(self, message: str, code: str = "llm_error"):
        super().__init__(code, message, 502)


# Streaming hook: called with the FULL text generated so far in the current attempt (cumulative, so a validation retry
# simply starts over). Used to show a model's reasoning live while it is still generating.
OnDelta = Callable[[str], Awaitable[None]]


class LLMClient(Protocol):
    model: str

    async def complete_structured(self, messages: list[dict], schema: type[T], *, name: str = "llm",
                                  on_delta: OnDelta | None = None) -> LLMResult[T]: ...


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        t = t.rsplit("```", 1)[0]
    return t.strip()


# JSON-schema keywords that local grammar-constrained decoding handles badly: llama.cpp compiles length/count bounds into
# huge repetition grammars, making a 3B model take minutes per answer. Pydantic still enforces them after decoding.
_HEAVY_KEYS = {"maxLength", "minLength", "pattern", "format", "title", "description", "examples", "default"}
_SMALL_COUNT_KEYS = {"minItems", "maxItems"}   # kept when small: cheap for the grammar, and they enforce e.g. "cite >= 1 source"


def decoding_schema(schema: type[BaseModel]) -> dict:
    """A lighter JSON schema for constrained decoding (structure + enums only); full validation stays in Pydantic."""
    def clean(node, is_mapping: bool = False):
        if isinstance(node, dict):
            if is_mapping:   # keys of "properties"/"$defs" are field/definition NAMES (a field may be called "title")
                return {k: clean(v) for k, v in node.items()}
            return {k: clean(v, is_mapping=k in ("properties", "$defs", "definitions"))
                    for k, v in node.items()
                    if k not in _HEAVY_KEYS and not (k in _SMALL_COUNT_KEYS and isinstance(v, int) and v > 8)}
        if isinstance(node, list):
            return [clean(x) for x in node]
        return node
    return clean(schema.model_json_schema())


def _truncate_overlong(data: Any, errors: Any) -> bool:
    """If the ONLY validation errors are over-long strings, cut those strings to their limit in place. Length limits are
    stripped from the decoding grammar (see above), so an over-long free-text note should not fail a whole agent step."""
    if not errors or any(e.get("type") != "string_too_long" for e in errors):
        return False
    for e in errors:
        node, loc = data, list(e["loc"])
        for key in loc[:-1]:
            node = node[key]
        limit = int(e.get("ctx", {}).get("max_length", 0))
        if limit <= 0 or not isinstance(node[loc[-1]], str):
            return False
        node[loc[-1]] = node[loc[-1]][: max(0, limit - 1)].rstrip() + "…"
    return True


class LiteLLMClient:
    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None, timeout_s: float = 120.0,
                 temperature: float = 0.1, max_validation_retries: int = 1, max_tokens: int = 1024):
        self.model, self.base_url, self.api_key = model, base_url, api_key
        self.timeout_s, self.temperature, self.max_validation_retries = timeout_s, temperature, max_validation_retries
        # hard cap per completion: small models under JSON-grammar decoding occasionally loop (e.g. endless whitespace);
        # a capped, truncated answer fails validation and gets the bounded re-ask instead of hanging until the timeout
        self.max_tokens = max_tokens

    async def _complete(self, msgs: list[dict], schema: type[BaseModel], temperature: float,
                        on_delta: OnDelta | None) -> tuple[str, Any, str | None]:
        import litellm  # imported lazily: heavy, and tests never need it

        kw: dict[str, Any] = dict(
            model=self.model, messages=msgs, api_base=self.base_url, api_key=self.api_key,
            response_format={"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": decoding_schema(schema)}},
            temperature=temperature, timeout=self.timeout_s, max_tokens=self.max_tokens)
        if on_delta is None:
            resp = await litellm.acompletion(**kw)
            return resp.choices[0].message.content or "", getattr(resp, "usage", None), getattr(resp.choices[0], "finish_reason", None)
        stream = await litellm.acompletion(**kw, stream=True, stream_options={"include_usage": True})
        text, usage, finish = "", None, None
        async for chunk in stream:
            if getattr(chunk, "usage", None):
                usage = chunk.usage
            if chunk.choices:
                ch = chunk.choices[0]
                piece = getattr(ch.delta, "content", None)
                if piece:
                    text += piece
                    try:
                        await on_delta(text)
                    except Exception:  # a UI-side hook must never break the model call
                        log.warning("llm_on_delta_failed", name=self.model)
                if getattr(ch, "finish_reason", None):
                    finish = ch.finish_reason
        return text, usage, finish

    async def complete_structured(self, messages: list[dict], schema: type[T], *, name: str = "llm",
                                  on_delta: OnDelta | None = None) -> LLMResult[T]:

        msgs = list(messages)
        temperature = self.temperature
        usage = Usage()
        t0 = time.perf_counter()
        last_err: str | None = None
        for attempt in range(1, self.max_validation_retries + 2):
            with traced_generation(name=name, model=self.model, input=msgs) as gen:
                try:
                    text, u, finish = await self._complete(msgs, schema, temperature, on_delta)
                except Exception as e:  # network, timeout, provider error
                    gen.fail(f"{type(e).__name__}")
                    log.warning("llm_call_failed", name=name, model=self.model, error_type=type(e).__name__)
                    raise LLMError(f"The language model is unavailable or timed out ({type(e).__name__}).") from e
                if u is not None:
                    usage.prompt_tokens += int(getattr(u, "prompt_tokens", 0) or 0)
                    usage.completion_tokens += int(getattr(u, "completion_tokens", 0) or 0)
                truncated = finish == "length"
                gen.finish(output=text, usage=usage)
            try:
                out = schema.model_validate_json(_strip_fences(text))
                return LLMResult(out, self.model, usage, (time.perf_counter() - t0) * 1000, attempt)
            except ValidationError as e:
                try:
                    data = json.loads(_strip_fences(text))
                    if _truncate_overlong(data, e.errors()):
                        log.info("llm_output_truncated_fields", name=name, fields=len(e.errors()))
                        return LLMResult(schema.model_validate(data), self.model, usage, (time.perf_counter() - t0) * 1000, attempt)
                except (ValueError, ValidationError, KeyError, IndexError, TypeError):
                    pass
                last_err = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
                log.info("llm_output_invalid", name=name, attempt=attempt, errors=last_err, truncated=truncated)
                if truncated:
                    # the model looped until the token cap: retry fresh (don't feed the runaway text back), nudging sampling
                    temperature = min(1.0, temperature + 0.3)
                    continue
                msgs = msgs + [{"role": "assistant", "content": text},
                               {"role": "user", "content": f"That JSON did not match the schema ({last_err}). "
                                                           "Reply with corrected JSON only."}]
        raise LLMError("The language model did not return valid structured output.", code="llm_invalid_output")


class FakeLLM:
    """Test double. `responses` is a list consumed in order (dict/str/BaseModel/Exception) or a callable(messages, schema)."""

    def __init__(self, responses: list[Any] | Callable[[list[dict], type], Any], model: str = "fake"):
        self.responses, self.model = responses, model
        self.calls: list[dict] = []

    async def complete_structured(self, messages: list[dict], schema: type[T], *, name: str = "llm",
                                  on_delta: OnDelta | None = None) -> LLMResult[T]:
        self.calls.append({"name": name, "messages": messages, "schema": schema.__name__})
        r = self.responses(messages, schema) if callable(self.responses) else self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        if isinstance(r, BaseModel):
            out = schema.model_validate(r.model_dump())
        elif isinstance(r, str):
            out = schema.model_validate_json(r)
        else:
            out = schema.model_validate(r)
        if on_delta is not None:   # replay the answer in a few cumulative chunks, like a streaming provider would
            text = out.model_dump_json()
            for i in range(1, 4):
                await on_delta(text[: len(text) * i // 3])
        return LLMResult(out, self.model, Usage(len(json.dumps(messages)) // 4, 20), 1.0, 1)


def client_from_settings(s) -> LiteLLMClient:
    return LiteLLMClient(model=s.llm_model, base_url=s.llm_base_url,
                         api_key=s.llm_api_key.get_secret_value() if s.llm_api_key else None,
                         timeout_s=s.llm_timeout_s, temperature=s.llm_temperature,
                         max_validation_retries=s.llm_max_validation_retries, max_tokens=s.llm_max_tokens)
