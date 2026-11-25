"""FastAPI entrypoint: `uvicorn app.main:app --reload`.

Serves the JSON API under /api and the two static pages under /web:
  /web/call.html  browser voice call (Web Speech API)
  /web/crm.html   CRM dashboard
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api import calls, crm, health
from app.core.config import get_settings
from app.core.db import engine
from app.core.logging import get_logger, setup_logging
from app.core.redis import redis_client
from app.rag.embeddings import get_embedder

settings = get_settings()
setup_logging(settings.log_level)
log = get_logger(__name__)
WEB_DIR = Path(__file__).resolve().parents[1] / "web"


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("api.startup", extra={"data": {"env": settings.app_env, "llm": f"{settings.llm_provider}/{settings.llm_model}"}})
    # Load the embedding model now, not on the first caller's question (cold load took ~18 s).
    await get_embedder().embed(["warm up"])
    yield
    await redis_client.aclose()
    await engine.dispose()


app = FastAPI(title="VoxSell API", version="0.2.0", lifespan=lifespan)
app.include_router(health.router)
app.include_router(calls.router)
app.include_router(crm.router)
app.mount("/web", StaticFiles(directory=WEB_DIR, html=True), name="web")


@app.get("/", include_in_schema=False)
async def index() -> RedirectResponse:
    return RedirectResponse("/web/crm.html")
