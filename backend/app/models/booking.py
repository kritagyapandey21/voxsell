"""Sales-rep availability slots and booked demo appointments.

Double-booking protection has two layers:
  1. The booking tool locks the slot row (SELECT ... FOR UPDATE) and checks `is_booked`.
  2. A partial unique index allows only one non-cancelled appointment per slot,
     so even a buggy code path cannot double-book. The database is the final referee.
"""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin


class AvailabilitySlot(IdMixin, TenantMixin, Base):
    __tablename__ = "availability_slots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "rep_name", "start_at"),
        Index("ix_slots_tenant_start", "tenant_id", "start_at"),
    )

    rep_name: Mapped[str]
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # stored in UTC
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_booked: Mapped[bool] = mapped_column(default=False)


class Appointment(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "appointments"
    __table_args__ = (
        Index(
            "uq_appointments_active_slot",
            "slot_id",
            unique=True,
            postgresql_where=text("status <> 'cancelled'"),
        ),
    )

    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    slot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("availability_slots.id", ondelete="CASCADE"))
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("calls.id", ondelete="SET NULL"))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(default="scheduled")  # scheduled | cancelled | completed
    meeting_url: Mapped[str | None]
    calendar_provider: Mapped[str] = mapped_column(default="internal")  # internal | google | calcom
    external_ref: Mapped[str | None]  # event id in the external calendar, if synced
