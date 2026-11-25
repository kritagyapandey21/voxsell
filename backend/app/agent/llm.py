"""Provider-agnostic LLM interface with failover. Swap models live with LLM_PROVIDER + LLM_MODEL.

OpenAI, Groq and Gemini all speak the OpenAI chat-completions protocol
(including tool calling), so one class covers all three: only the base URL and
API key change. The rest of the agent depends only on `LLM.complete`.

`get_llm()` always returns a `FallbackLLM`: each model gets a second try, then
the next model in LLM_FALLBACKS takes over, so a free-tier rate limit can't kill a live call.
"""
import asyncio
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

from openai import APIError, APIStatusError, AsyncOpenAI

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

BASE_URLS = {
    "openai": None,  # SDK default
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}
NO_RETRY_STATUSES = {401, 403, 404}  # bad key / unknown model: retrying won't help


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON string, validated by the tool registry


@dataclass
class LLMResult:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    # ms from request to the first content or tool-call token. For reasoning models this
    # includes the "thinking" time: on a call, that's dead air before the first word.
    ttft_ms: int | None = None


class LLM(Protocol):
    name: str

    async def complete(self, messages: list[dict], tools: list[dict]) -> LLMResult: ...


class OpenAICompatibleLLM:
    def __init__(self, provider: str, model: str, api_key: str, reasoning_effort: str = ""):
        # max_retries=0: the SDK would otherwise sleep through a 429 for as long as the
        # server asks. FallbackLLM decides instead: short wait, or switch models.
        self._client = AsyncOpenAI(api_key=api_key, base_url=BASE_URLS[provider], timeout=10, max_retries=0)
        self._model = model
        self._reasoning_effort = reasoning_effort  # gpt-oss / o-series only; "low" keeps latency down
        self.name = f"{provider}/{model}"

    async def complete(self, messages: list[dict], tools: list[dict]) -> LLMResult:
        """Streams the response so we can time the first token. Phase 2 will also stream it on to TTS."""
        kwargs: dict = {"tools": tools} if tools else {}
        if self._reasoning_effort:
            kwargs["reasoning_effort"] = self._reasoning_effort
        started = time.perf_counter()
        stream = await self._client.chat.completions.create(
            model=self._model, messages=messages, temperature=0.3, stream=True,
            stream_options={"include_usage": True}, **kwargs,
        )
        content: list[str] = []
        calls: dict[int, dict] = {}  # tool calls arrive in fragments, keyed by index
        usage: dict = {}
        ttft_ms = None
        async for chunk in stream:
            if chunk.usage:
                usage = chunk.usage.model_dump()
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if ttft_ms is None and (delta.content or delta.tool_calls):
                ttft_ms = round((time.perf_counter() - started) * 1000)
            if delta.content:
                content.append(delta.content)
            for fragment in delta.tool_calls or []:
                call = calls.setdefault(fragment.index, {"id": "", "name": "", "arguments": ""})
                call["id"] = fragment.id or call["id"]
                if fragment.function:
                    call["name"] += fragment.function.name or ""
                    call["arguments"] += fragment.function.arguments or ""
        tool_calls = [ToolCall(c["id"], c["name"], c["arguments"]) for _, c in sorted(calls.items())]
        return LLMResult(content="".join(content) or None, tool_calls=tool_calls, usage=usage, ttft_ms=ttft_ms)


def _retry_after(exc: APIError) -> float:
    """Seconds the provider asks us to wait before retrying (0.5 s for transient errors)."""
    if isinstance(exc, APIStatusError):
        header = exc.response.headers.get("retry-after")
        if header:
            try:
                return float(header)
            except ValueError:
                pass
        if exc.status_code == 429:
            return 60.0  # rate-limited with no hint: assume it's long, so fail over
    return 0.5


class FallbackLLM:
    """Try each model in order: up to 2 attempts each, then fail over to the next one.

    A model that failed is skipped for COOLDOWN_S, so later turns don't pay for the
    failed attempt again. `max_wait_s` caps how long we'll wait on a 429 before
    failing over: ~2 s on a live call, longer for offline evals.
    """

    COOLDOWN_S = 60

    def __init__(self, chain: list[LLM], max_wait_s: float = 2.0):
        self.chain, self.max_wait_s = chain, max_wait_s
        self._down_until = [0.0] * len(chain)
        self.last_used = chain[0].name

    @property
    def name(self) -> str:
        return self.chain[0].name

    async def complete(self, messages: list[dict], tools: list[dict]) -> LLMResult:
        now = time.monotonic()
        order = [i for i in range(len(self.chain)) if self._down_until[i] <= now] or list(range(len(self.chain)))
        last_error: Exception | None = None
        for i in order:
            llm = self.chain[i]
            for attempt in (1, 2):
                try:
                    result = await llm.complete(messages, tools)
                except APIError as exc:
                    last_error = exc
                    status = getattr(exc, "status_code", None)
                    wait = _retry_after(exc)
                    log.warning("llm.error", extra={"data": {
                        "llm": llm.name, "attempt": attempt, "error": type(exc).__name__, "status": status, "retry_after_s": wait,
                    }})
                    if attempt == 1 and status not in NO_RETRY_STATUSES and wait <= self.max_wait_s:
                        await asyncio.sleep(wait)
                        continue
                    break
                if i != 0:
                    log.warning("llm.served_by_fallback", extra={"data": {"llm": llm.name, "primary": self.name}})
                self.last_used = llm.name
                return result
            self._down_until[i] = time.monotonic() + self.COOLDOWN_S
        raise last_error or RuntimeError("no LLM available")


def build_llm(provider: str, model: str, reasoning_effort: str | None = None) -> LLM | None:
    """One model from a provider + model name; None if its API key is missing.

    reasoning_effort defaults to LLM_REASONING_EFFORT; pass "" for models that don't support it.
    """
    settings = get_settings()
    if provider == "mock":
        from app.agent.mock_llm import MockLLM

        return MockLLM()
    key = {"openai": settings.openai_api_key, "groq": settings.groq_api_key, "gemini": settings.gemini_api_key}.get(provider, "")
    if not key:
        log.warning("llm.missing_api_key", extra={"data": {"provider": provider, "model": model}})
        return None
    effort = settings.llm_reasoning_effort if reasoning_effort is None else reasoning_effort
    return OpenAICompatibleLLM(provider, model, key, effort)


def parse_spec(spec: str) -> tuple[str, str]:
    """'groq:openai/gpt-oss-20b' -> ('groq', 'openai/gpt-oss-20b')."""
    provider, _, model = spec.strip().partition(":")
    return provider, model


@lru_cache
def get_llm() -> LLM:
    settings = get_settings()
    primary = build_llm(settings.llm_provider, settings.llm_model)
    if primary is None:
        # Graceful fallback: the demo keeps working, and the log says why.
        log.warning("llm.no_api_key_fallback_to_mock", extra={"data": {"provider": settings.llm_provider}})
        return build_llm("mock", "")
    if primary.name == "mock":
        return primary
    fallbacks = [llm for spec in settings.llm_fallbacks.split(",") if spec.strip() for llm in [build_llm(*parse_spec(spec))] if llm]
    return FallbackLLM([primary, *fallbacks], max_wait_s=settings.llm_max_rate_limit_wait_s)
