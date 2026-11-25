"""FastAPI entrypoint: `uvicorn app.main:app --reload`."""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health
from app.core.config import get_settings
from app.core.db import engine
from app.core.logging import get_logger, setup_logging
from app.core.redis import redis_client

settings = get_settings()
setup_logging(settings.log_level)
log = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("api.startup", extra={"data": {"env": settings.app_env, "llm": f"{settings.llm_provider}/{settings.llm_model}"}})
    yield
    await redis_client.aclose()
    await engine.dispose()


app = FastAPI(title="VoxSell API", version="0.1.0", lifespan=lifespan)
app.include_router(health.router)
