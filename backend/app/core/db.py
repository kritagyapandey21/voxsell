"""Async SQLAlchemy engine + session factory (one pool per process)."""
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

settings = get_settings()

if settings.app_env == "test":
    # Tests run each test in its own event loop; pooled connections would be tied
    # to a closed loop. NullPool opens a fresh connection per session instead.
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
else:
    engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=True,  # drop dead connections after a DB restart instead of erroring
        pool_size=10,
        max_overflow=20,
    )

# expire_on_commit=False: objects stay readable after commit (common async gotcha).
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, always closed."""
    async with SessionLocal() as session:
        yield session
