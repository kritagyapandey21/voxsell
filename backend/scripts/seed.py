"""Seed the demo tenant: `python -m scripts.seed` (run from backend/).

Idempotent by design: it deletes the demo tenant first (ON DELETE CASCADE wipes
all of its rows), then recreates everything, including the knowledge base.
Run it before every demo for a clean, predictable state.
"""
import asyncio
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import SessionLocal, engine
from app.core.security import hash_password
from app.models import Appointment, AvailabilitySlot, Deal, Lead, LeadStage, Note, Tenant, User, UserRole
from app.rag.embeddings import Embedder, get_embedder
from app.rag.ingest import ingest_text, load_source
from scripts.seed_data import ADMIN, DEALS, LEADS, PREBOOKED_LEAD_EMAIL, PRIOR_NOTES, TENANT, generate_slots

BACKEND_DIR = Path(__file__).resolve().parents[1]
KB_DIR = BACKEND_DIR / "data" / "kb" / "cloudbooks"


async def create_demo_tenant(db: AsyncSession, *, slug: str = TENANT["slug"], embedder: Embedder | None = None) -> Tenant:
    """Build the full CloudBooks demo tenant. Tests reuse this with a random slug."""
    await db.execute(delete(Tenant).where(Tenant.slug == slug))

    tenant = Tenant(**{**TENANT, "slug": slug})
    db.add(tenant)
    await db.flush()  # assigns tenant.id for the rows below
    tid = tenant.id

    db.add(User(
        tenant_id=tid, email=ADMIN["email"], full_name=ADMIN["full_name"],
        password_hash=hash_password(ADMIN["password"]), role=UserRole.ADMIN,
    ))
    leads = {spec["email"]: Lead(tenant_id=tid, **spec) for spec in LEADS}
    db.add_all(leads.values())
    await db.flush()

    db.add_all(Note(tenant_id=tid, lead_id=leads[email].id, author="ai", body=body) for email, body in PRIOR_NOTES.items())
    db.add_all(
        Deal(tenant_id=tid, lead_id=leads[email].id, title=title, plan=plan, amount=amount, status=status)
        for email, (title, plan, amount, status) in DEALS.items()
    )

    today = datetime.now(ZoneInfo(TENANT["timezone"])).date()
    slots = [
        AvailabilitySlot(tenant_id=tid, rep_name=rep, start_at=start, end_at=end)
        for rep, start, end in generate_slots(today, tz=TENANT["timezone"])
    ]
    db.add_all(slots)
    await db.flush()

    # The demo_booked lead holds the earliest slot, so the CRM shows a real booking.
    first_slot = min(slots, key=lambda s: s.start_at)
    first_slot.is_booked = True
    booked_lead = leads[PREBOOKED_LEAD_EMAIL]
    assert booked_lead.stage == LeadStage.DEMO_BOOKED
    db.add(Appointment(
        tenant_id=tid, lead_id=booked_lead.id, slot_id=first_slot.id,
        start_at=first_slot.start_at, end_at=first_slot.end_at, meeting_url="https://meet.example/cloudbooks-demo",
    ))

    embedder = embedder or get_embedder()
    for path in sorted(KB_DIR.glob("*.md")):
        title, source_type, text = load_source(str(path))
        await ingest_text(
            db, tid, title=title, source_type=source_type, text=text, embedder=embedder,
            source_uri=path.relative_to(BACKEND_DIR).as_posix(),
        )
    return tenant


async def seed() -> None:
    embedder = get_embedder()
    async with SessionLocal() as db:
        await create_demo_tenant(db, embedder=embedder)
        await db.commit()
    await engine.dispose()
    print(
        f"Seeded tenant '{TENANT['slug']}': {len(LEADS)} leads, {len(PRIOR_NOTES)} notes, {len(DEALS)} deals, "
        f"demo slots, and the KB from {KB_DIR.name}/ (embeddings: {embedder.model_id}).\n"
        f"Dashboard login: {ADMIN['email']} / {ADMIN['password']}"
    )


if __name__ == "__main__":
    asyncio.run(seed())
