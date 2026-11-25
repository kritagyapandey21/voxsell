"""Tool registry: decorate an async function and the LLM can call it.

    class WeatherArgs(BaseModel):
        city: str = Field(description="City name")

    @tool("Get the weather for a city.")
    async def get_weather(args: WeatherArgs, ctx: ToolContext) -> dict:
        return {"forecast": "sunny"}

The function name becomes the tool name, the Pydantic model becomes the JSON
schema the LLM sees (field descriptions included), and arguments are validated
before your code runs. Invalid arguments or a crash go back to the LLM as
{"error": ...}, so it can correct itself instead of the call dying.
"""
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import get_type_hints

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.state import ConversationState
from app.core.logging import get_logger

log = get_logger(__name__)


@dataclass
class ToolContext:
    db: AsyncSession
    state: ConversationState


Handler = Callable[[BaseModel, ToolContext], Awaitable[dict]]


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Handler

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": _compact(self.args_model.model_json_schema())},
        }


def _compact(schema):
    """Drop Pydantic's auto-generated 'title' keys: they cost prompt tokens on every LLM call and add nothing."""
    if isinstance(schema, dict):
        return {k: _compact(v) for k, v in schema.items() if k != "title"}
    if isinstance(schema, list):
        return [_compact(v) for v in schema]
    return schema


REGISTRY: dict[str, Tool] = {}


def tool(description: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        args_model = get_type_hints(fn)["args"]
        REGISTRY[fn.__name__] = Tool(fn.__name__, description, args_model, fn)
        return fn

    return register


def tool_schemas() -> list[dict]:
    return [t.schema() for t in REGISTRY.values()]


async def execute_tool(name: str, raw_args: str, ctx: ToolContext) -> tuple[dict, dict]:
    """Run a tool call from the LLM. Returns (parsed args, result). Never raises."""
    tool_ = REGISTRY.get(name)
    if tool_ is None:
        return {}, {"error": f"Unknown tool '{name}'. Available: {sorted(REGISTRY)}"}
    try:
        args = tool_.args_model.model_validate_json(raw_args or "{}")
    except ValidationError as exc:
        return {}, {"error": f"Invalid arguments: {exc.errors(include_url=False)}"}

    started = time.perf_counter()
    try:
        result = await tool_.handler(args, ctx)
    except Exception:
        log.exception("tool.failed", extra={"data": {"tool": name}})
        result = {"error": "The tool failed. Apologise briefly and offer a follow-up instead."}
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    log.info("tool.called", extra={"data": {"tool": name, "ms": elapsed_ms, "args": json.loads(args.model_dump_json())}})
    return args.model_dump(mode="json", exclude_none=True), result
