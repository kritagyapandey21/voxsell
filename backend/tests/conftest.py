"""Shared test setup.

Tests never call paid APIs: the LLM and embeddings are forced to offline providers
before any app module reads settings. DB tests each get a throwaway tenant
(random slug), deleted afterwards. Tenant isolation is what makes it safe to
run them against the same database as the demo. Without Postgres they're skipped.
"""
import os

os.environ.update(APP_ENV="test", LLM_PROVIDER="mock", EMBEDDING_PROVIDER="hash")

import uuid  # noqa: E402

import pytest  # noqa: E402
from sqlalchemy import delete, text  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.models import Tenant  # noqa: E402
from app.rag.embeddings import HashEmbedder  # noqa: E402


async def _db_available() -> bool:
    try:
        async with SessionLocal() as db:
            await db.execute(text("SELECT 1"))
        return True
    except Exception:  # connection refused, DNS failure, etc.
        return False


@pytest.fixture
async def demo_tenant() -> Tenant:
    if not await _db_available():
        pytest.skip("Postgres not reachable (start it with: docker compose up -d db)")
    from scripts.seed import create_demo_tenant

    async with SessionLocal() as db:
        tenant = await create_demo_tenant(db, slug=f"test-{uuid.uuid4().hex[:8]}", embedder=HashEmbedder())
        await db.commit()
    yield tenant
    async with SessionLocal() as db:
        await db.execute(delete(Tenant).where(Tenant.id == tenant.id))
        await db.commit()
