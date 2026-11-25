"""Tenants (customer companies using VoxSell) and their dashboard users."""
from enum import StrEnum

from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin


class Tenant(IdMixin, TimestampMixin, Base):
    __tablename__ = "tenants"

    name: Mapped[str]
    slug: Mapped[str] = mapped_column(unique=True)
    timezone: Mapped[str] = mapped_column(default="Asia/Kolkata")
    # Company blurb, agent persona name, currency, etc. Read into the system prompt.
    profile: Mapped[dict] = mapped_column(JSONB, default=dict)


class UserRole(StrEnum):
    ADMIN = "admin"      # manage users, KB, settings
    MANAGER = "manager"  # edit leads, listen to calls
    VIEWER = "viewer"    # read-only dashboard


class User(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "email"),)

    email: Mapped[str]
    full_name: Mapped[str]
    password_hash: Mapped[str]
    # Stored as plain strings (not Postgres ENUMs) so adding a value needs no migration.
    role: Mapped[str] = mapped_column(default=UserRole.VIEWER)
