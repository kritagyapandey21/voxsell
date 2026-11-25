"""Provider-agnostic LLM interface. Swap models live with LLM_PROVIDER + LLM_MODEL.

OpenAI, Groq and Gemini all speak the OpenAI chat-completions protocol
(including tool calling), so one class covers all three: only the base URL
and API key change. The rest of the agent depends only on `LLM.complete`.
"""
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

BASE_URLS = {
    "openai": None,  # SDK default
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}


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


class LLM(Protocol):
    name: str

    async def complete(self, messages: list[dict], tools: list[dict]) -> LLMResult: ...


class OpenAICompatibleLLM:
    def __init__(self, provider: str, model: str, api_key: str):
        from openai import AsyncOpenAI

        # Short timeout + one retry: on a phone call, a slow answer is as bad as none.
        self._client = AsyncOpenAI(api_key=api_key, base_url=BASE_URLS[provider], timeout=15, max_retries=1)
        self._model = model
        self.name = f"{provider}/{model}"

    async def complete(self, messages: list[dict], tools: list[dict]) -> LLMResult:
        kwargs = {"tools": tools} if tools else {}
        response = await self._client.chat.completions.create(
            model=self._model, messages=messages, temperature=0.3, **kwargs
        )
        message = response.choices[0].message
        calls = [ToolCall(c.id, c.function.name, c.function.arguments) for c in message.tool_calls or []]
        usage = response.usage.model_dump() if response.usage else {}
        return LLMResult(content=message.content, tool_calls=calls, usage=usage)


@lru_cache
def get_llm() -> LLM:
    settings = get_settings()
    provider = settings.llm_provider
    key = {"openai": settings.openai_api_key, "groq": settings.groq_api_key, "gemini": settings.gemini_api_key}.get(
        provider, ""
    )
    if provider != "mock" and not key:
        # Graceful fallback: the demo keeps working, and the log says why.
        log.warning("llm.no_api_key_fallback_to_mock", extra={"data": {"provider": provider}})
        provider = "mock"
    if provider == "mock":
        from app.agent.mock_llm import MockLLM

        return MockLLM()
    return OpenAICompatibleLLM(provider, settings.llm_model, key)
