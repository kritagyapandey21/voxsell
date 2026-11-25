"""Structured JSON logging with per-call context.

`bind_context(call_id=..., trace_id=...)` stores ids in a contextvar, so every log
line written anywhere during that call (agent, RAG, tools) carries the same ids
without threading them through every function signature. Contextvars are
asyncio-safe: two concurrent calls never see each other's ids.

Usage:
    log = get_logger(__name__)
    log.info("rag.search", extra={"data": {"query": q, "hits": 3}})
"""
import contextvars
import json
import logging
import sys
from datetime import datetime, timezone

_context: contextvars.ContextVar[dict] = contextvars.ContextVar("log_context", default={})


def bind_context(**fields) -> contextvars.Token:
    """Add fields to the log context; returns a token for `reset_context`."""
    return _context.set({**_context.get(), **fields})


def reset_context(token: contextvars.Token) -> None:
    _context.reset(token)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            **_context.get(),
        }
        payload.update(getattr(record, "data", None) or {})
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        # ensure_ascii=False keeps Hindi text readable in logs.
        return json.dumps(payload, default=str, ensure_ascii=False)


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for noisy in ("httpx", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
