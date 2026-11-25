"""Shared API dependencies."""
import uuid

from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.models import Tenant


async def current_tenant_id(db: AsyncSession = Depends(get_session)) -> uuid.UUID:
    """MVP: everything runs as the demo tenant. Production: tenant_id comes from the JWT
    claim and Postgres row-level security enforces it (see docs/security.md)."""
    tenant_id = await db.scalar(select(Tenant.id).where(Tenant.slug == get_settings().default_tenant_slug))
    if tenant_id is None:
        raise HTTPException(503, "Demo tenant not seeded. Run: python -m scripts.seed")
    return tenant_id
