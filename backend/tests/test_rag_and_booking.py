"""DB tests: hybrid retrieval, tenant isolation, ingestion idempotency, booking races."""
import asyncio
import uuid

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.core.db import SessionLocal
from app.crm.booking import SlotUnavailable, book_slot, find_open_slots
from app.models import Appointment, KbChunk, Lead, Tenant
from app.rag.embeddings import HashEmbedder
from app.rag.ingest import ingest_text
from app.rag.search import hybrid_search

EMBEDDER = HashEmbedder()


async def search(tenant_id, query):
    async with SessionLocal() as db:
        return await hybrid_search(db, tenant_id, query, EMBEDDER)


# ---- RAG ----------------------------------------------------------------------
async def test_finds_tally_migration_answer(demo_tenant):
    hits = await search(demo_tenant.id, "migrate from Tally")
    assert hits and "Tally" in hits[0].source


async def test_plan_price_question_ranks_that_plan_first(demo_tenant):
    """Regression: heading-weighted full-text search (migration 0003). Before it, this returned the CA-program FAQ."""
    hits = await search(demo_tenant.id, "What does the Growth plan cost?")
    assert "Growth plan" in hits[0].source


async def test_hinglish_query_still_finds_pricing(demo_tenant):
    hits = await search(demo_tenant.id, "Starter plan ka price kitna hai")
    assert any("Starter plan" in h.source for h in hits)


async def test_nonsense_query_finds_nothing(demo_tenant):
    assert await search(demo_tenant.id, "quantum blockchain spaceship") == []


async def test_retrieval_is_tenant_scoped(demo_tenant):
    async with SessionLocal() as db:
        other = Tenant(name="Other", slug=f"other-{uuid.uuid4().hex[:8]}")
        db.add(other)
        await db.flush()
        await ingest_text(db, other.id, title="Secret", source_type="md", source_uri="secret.md",
                          text="# Secret\nZebrafruit pricing is confidential.", embedder=EMBEDDER)
        await db.commit()
    try:
        assert await search(demo_tenant.id, "Zebrafruit") == []
        assert await search(other.id, "Zebrafruit")
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(Tenant).where(Tenant.id == other.id))
            await db.commit()


async def test_reingesting_unchanged_doc_is_a_no_op(demo_tenant):
    async with SessionLocal() as db:
        kwargs = dict(title="T", source_type="md", source_uri="t.md", text="# T\nhello world", embedder=EMBEDDER)
        first = await ingest_text(db, demo_tenant.id, **kwargs)
        await db.commit()
        second = await ingest_text(db, demo_tenant.id, **kwargs)
        count = await db.scalar(select(func.count()).where(KbChunk.document_id == first.id))
    assert first.id == second.id and count == 1


# ---- booking ------------------------------------------------------------------
async def _two_leads_and_slot(tenant_id):
    async with SessionLocal() as db:
        leads = (await db.scalars(select(Lead.id).where(Lead.tenant_id == tenant_id).limit(2))).all()
        [slot] = await find_open_slots(db, tenant_id, "Asia/Kolkata", limit=1)
    return leads, slot.id


async def test_concurrent_bookings_of_same_slot_only_one_wins(demo_tenant):
    (lead_a, lead_b), slot_id = await _two_leads_and_slot(demo_tenant.id)

    async def attempt(lead_id):
        async with SessionLocal() as db:
            try:
                await book_slot(db, demo_tenant.id, lead_id, slot_id)
                await db.commit()
                return "booked"
            except SlotUnavailable:
                return "rejected"

    results = await asyncio.gather(attempt(lead_a), attempt(lead_b))
    assert sorted(results) == ["booked", "rejected"]


async def test_unique_index_blocks_double_booking_even_without_the_lock(demo_tenant):
    (lead_a, lead_b), slot_id = await _two_leads_and_slot(demo_tenant.id)
    async with SessionLocal() as db:
        await book_slot(db, demo_tenant.id, lead_a, slot_id)
        await db.commit()
        slot_row = await db.scalar(select(Appointment).where(Appointment.slot_id == slot_id))
        db.add(Appointment(tenant_id=demo_tenant.id, lead_id=lead_b, slot_id=slot_id,
                           start_at=slot_row.start_at, end_at=slot_row.end_at))  # bypasses book_slot entirely
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_booked_slot_is_no_longer_offered(demo_tenant):
    (lead_a, _), slot_id = await _two_leads_and_slot(demo_tenant.id)
    async with SessionLocal() as db:
        await book_slot(db, demo_tenant.id, lead_a, slot_id)
        await db.commit()
        offered = await find_open_slots(db, demo_tenant.id, "Asia/Kolkata", limit=10)
    assert slot_id not in {s.id for s in offered}


# ---- relevance gate (search tool) ---------------------------------------------
@pytest.mark.parametrize(("query", "found", "missing"), [
    ("Do you have a SOC 2 Type II report?", False, ["SOC", "II"]),  # retrieves "Reports": must NOT count as found
    ("Does CloudBooks integrate with SAP?", False, ["SAP"]),
    ("GST e-invoicing support", True, []),
    ("Can I bill US customers in dollars?", True, []),  # "US" is not a key term
])
async def test_search_tool_flags_questions_the_kb_cannot_answer(demo_tenant, query, found, missing):
    from app.agent.state import ConversationState
    from app.agent.tools import ToolContext, execute_tool
    state = ConversationState(tenant_id=demo_tenant.id, lead_id=uuid.uuid4(), call_id=uuid.uuid4(), timezone="Asia/Kolkata")
    async with SessionLocal() as db:
        _, result = await execute_tool("search_knowledge_base", f'{{"query": "{query}"}}', ToolContext(db=db, state=state))
    assert result["found"] is found
    assert result.get("missing_terms", []) == missing
