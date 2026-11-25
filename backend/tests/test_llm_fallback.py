"""FallbackLLM: retry once, then fail over; skip a failed model for a cooldown."""
import httpx
import pytest
from openai import APIConnectionError, AuthenticationError, RateLimitError

from app.agent.llm import FallbackLLM, LLMResult


def _status_error(cls, status: int, retry_after: str | None = None):
    headers = {"retry-after": retry_after} if retry_after else {}
    response = httpx.Response(status, headers=headers, request=httpx.Request("POST", "https://x"))
    return cls("boom", response=response, body=None)


class FakeLLM:
    def __init__(self, name: str, failures: list[Exception]):
        self.name, self.failures, self.calls = name, list(failures), 0

    async def complete(self, messages, tools):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return LLMResult(content=f"from {self.name}")


async def test_transient_error_is_retried_on_the_same_model():
    primary = FakeLLM("primary", [APIConnectionError(request=httpx.Request("POST", "https://x"))])
    llm = FallbackLLM([primary, FakeLLM("backup", [])])
    assert (await llm.complete([], [])).content == "from primary"
    assert primary.calls == 2


async def test_long_rate_limit_fails_over_immediately():
    primary = FakeLLM("primary", [_status_error(RateLimitError, 429, retry_after="30")])
    backup = FakeLLM("backup", [])
    llm = FallbackLLM([primary, backup], max_wait_s=2)
    assert (await llm.complete([], [])).content == "from backup"
    assert primary.calls == 1 and llm.last_used == "backup"


async def test_failed_model_is_skipped_during_cooldown():
    primary = FakeLLM("primary", [_status_error(RateLimitError, 429, retry_after="30")])
    llm = FallbackLLM([primary, FakeLLM("backup", [])])
    await llm.complete([], [])
    await llm.complete([], [])
    assert primary.calls == 1  # second turn went straight to the backup


async def test_bad_api_key_is_not_retried():
    primary = FakeLLM("primary", [_status_error(AuthenticationError, 401)])
    llm = FallbackLLM([primary, FakeLLM("backup", [])])
    assert (await llm.complete([], [])).content == "from backup"
    assert primary.calls == 1


async def test_raises_when_every_model_fails():
    errors = lambda: [_status_error(RateLimitError, 429, "30")]  # noqa: E731
    llm = FallbackLLM([FakeLLM("a", errors()), FakeLLM("b", errors())])
    with pytest.raises(RateLimitError):
        await llm.complete([], [])
