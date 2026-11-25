"""Availability lookup and race-safe demo booking.

`book_slot` locks the slot row (SELECT ... FOR UPDATE). If two calls try to book the same
slot at once, the second waits, then sees `is_booked` and fails cleanly.
The partial unique index `uq_appointments_active_slot` is the backstop.
"""
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Appointment, AvailabilitySlot, Lead, LeadStage

MIN_NOTICE = timedelta(hours=2)  # don't offer a demo starting in 10 minutes


class SlotUnavailable(Exception):
    pass


def format_slot(start_at: datetime, tz: str) -> str:
    """'Thu 27 Nov, 10:30 AM IST': what the agent reads out."""
    local = start_at.astimezone(ZoneInfo(tz))
    return local.strftime("%a %d %b, %I:%M %p ") + local.tzname()


async def find_open_slots(
    db: AsyncSession, tenant_id: uuid.UUID, tz: str, *, on_date: date | None = None,
    time_of_day: str = "any", limit: int = 3,
) -> list[AvailabilitySlot]:
    """Earliest open slots, one per start time (we don't need to name the rep)."""
    query = select(AvailabilitySlot).where(
        AvailabilitySlot.tenant_id == tenant_id,
        AvailabilitySlot.is_booked.is_(False),
        AvailabilitySlot.start_at >= datetime.now(timezone.utc) + MIN_NOTICE,
    )
    if on_date:
        zone = ZoneInfo(tz)
        day_start = datetime.combine(on_date, time.min, tzinfo=zone)
        query = query.where(AvailabilitySlot.start_at >= day_start, AvailabilitySlot.start_at < day_start + timedelta(days=1))

    slots, seen = [], set()
    for slot in await db.scalars(query.order_by(AvailabilitySlot.start_at).limit(100)):
        hour = slot.start_at.astimezone(ZoneInfo(tz)).hour
        if (time_of_day == "morning" and hour >= 12) or (time_of_day == "afternoon" and hour < 12):
            continue
        if slot.start_at not in seen:
            seen.add(slot.start_at)
            slots.append(slot)
        if len(slots) == limit:
            break
    return slots


async def book_slot(
    db: AsyncSession, tenant_id: uuid.UUID, lead_id: uuid.UUID, slot_id: uuid.UUID, call_id: uuid.UUID | None = None
) -> Appointment:
    """Book a slot or raise SlotUnavailable. The caller commits."""
    slot = await db.scalar(
        select(AvailabilitySlot)
        .where(AvailabilitySlot.id == slot_id, AvailabilitySlot.tenant_id == tenant_id)
        .with_for_update()  # row lock held until commit/rollback
    )
    if slot is None or slot.is_booked:
        raise SlotUnavailable(str(slot_id))

    slot.is_booked = True
    appointment = Appointment(
        tenant_id=tenant_id, lead_id=lead_id, slot_id=slot.id, call_id=call_id,
        start_at=slot.start_at, end_at=slot.end_at,
        meeting_url=f"https://meet.example/demo-{uuid.uuid4().hex[:8]}",
    )
    db.add(appointment)
    lead = await db.get(Lead, lead_id)
    lead.stage = LeadStage.DEMO_BOOKED
    try:
        await db.flush()
    except IntegrityError as exc:  # unique index caught a double-booking the lock didn't
        raise SlotUnavailable(str(slot_id)) from exc
    return appointment
