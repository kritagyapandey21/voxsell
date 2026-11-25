"""Seed the demo tenant: `python -m scripts.seed` (run from backend/).

Idempotent by design: it deletes the demo tenant first (ON DELETE CASCADE wipes
all of its rows), then recreates everything. Run it before every demo for a
clean, predictable state.
"""
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete

from app.core.db import SessionLocal, engine
from app.core.security import hash_password
from app.models import Appointment, AvailabilitySlot, Deal, Lead, LeadStage, Note, Tenant, User, UserRole
from scripts.seed_data import ADMIN, DEALS, LEADS, PREBOOKED_LEAD_EMAIL, PRIOR_NOTES, TENANT, generate_slots


async def seed() -> None:
    async with SessionLocal() as session:
        await session.execute(delete(Tenant).where(Tenant.slug == TENANT["slug"]))

        tenant = Tenant(**TENANT)
        session.add(tenant)
        await session.flush()  # assigns tenant.id for the rows below
        tid = tenant.id

        session.add(User(
            tenant_id=tid, email=ADMIN["email"], full_name=ADMIN["full_name"],
            password_hash=hash_password(ADMIN["password"]), role=UserRole.ADMIN,
        ))

        leads = {spec["email"]: Lead(tenant_id=tid, **spec) for spec in LEADS}
        session.add_all(leads.values())
        await session.flush()

        session.add_all(
            Note(tenant_id=tid, lead_id=leads[email].id, author="ai", body=body)
            for email, body in PRIOR_NOTES.items()
        )
        session.add_all(
            Deal(tenant_id=tid, lead_id=leads[email].id, title=title, plan=plan, amount=amount, status=status)
            for email, (title, plan, amount, status) in DEALS.items()
        )

        today = datetime.now(ZoneInfo(TENANT["timezone"])).date()
        slots = [
            AvailabilitySlot(tenant_id=tid, rep_name=rep, start_at=start, end_at=end)
            for rep, start, end in generate_slots(today, tz=TENANT["timezone"])
        ]
        session.add_all(slots)
        await session.flush()

        # The demo_booked lead holds the earliest slot, so the CRM shows a real booking.
        first_slot = min(slots, key=lambda s: s.start_at)
        first_slot.is_booked = True
        booked_lead = leads[PREBOOKED_LEAD_EMAIL]
        assert booked_lead.stage == LeadStage.DEMO_BOOKED
        session.add(Appointment(
            tenant_id=tid, lead_id=booked_lead.id, slot_id=first_slot.id,
            start_at=first_slot.start_at, end_at=first_slot.end_at,
            meeting_url="https://meet.example/cloudbooks-demo",
        ))

        await session.commit()

    await engine.dispose()
    print(
        f"Seeded tenant '{TENANT['slug']}': {len(leads)} leads, {len(PRIOR_NOTES)} notes, "
        f"{len(DEALS)} deals, {len(slots)} slots.\n"
        f"Dashboard login: {ADMIN['email']} / {ADMIN['password']}"
    )


if __name__ == "__main__":
    asyncio.run(seed())
