"""CRM read API for the dashboard: leads, lead detail (calls, transcript, tasks), stats."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Float, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_tenant_id
from app.core.db import get_session
from app.models import Appointment, Call, CallTurn, Lead, Note, Task

router = APIRouter(prefix="/api", tags=["crm"])


def _lead_row(lead: Lead) -> dict:
    return {
        "id": lead.id, "name": lead.full_name, "company": lead.company, "job_title": lead.job_title,
        "stage": lead.stage, "language": lead.language, "bant_score": lead.bant_score, "bant": lead.bant,
        "sentiment": lead.sentiment, "next_action": lead.next_action, "last_contacted_at": lead.last_contacted_at,
    }


@router.get("/leads")
async def list_leads(tenant_id: uuid.UUID = Depends(current_tenant_id), db: AsyncSession = Depends(get_session)) -> list[dict]:
    leads = await db.scalars(
        select(Lead).where(Lead.tenant_id == tenant_id)
        .order_by(Lead.last_contacted_at.desc().nulls_last(), Lead.first_name)
    )
    return [_lead_row(lead) for lead in leads]


@router.get("/leads/{lead_id}")
async def lead_detail(lead_id: uuid.UUID, tenant_id: uuid.UUID = Depends(current_tenant_id),
                      db: AsyncSession = Depends(get_session)) -> dict:
    lead = await db.scalar(select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise HTTPException(404, "Lead not found")
    calls = (await db.scalars(select(Call).where(Call.lead_id == lead_id).order_by(Call.started_at.desc()))).all()
    turns = (await db.scalars(
        select(CallTurn).where(CallTurn.call_id.in_([c.id for c in calls])).order_by(CallTurn.seq)
    )).all() if calls else []
    by_call: dict = {}
    for t in turns:
        by_call.setdefault(t.call_id, []).append(
            {"role": t.role, "text": t.text, "tool": t.tool_name, "latency": t.latency, "language": t.language}
        )
    appointments = await db.scalars(select(Appointment).where(Appointment.lead_id == lead_id).order_by(Appointment.start_at))
    tasks = await db.scalars(select(Task).where(Task.lead_id == lead_id).order_by(Task.created_at.desc()))
    notes = await db.scalars(select(Note).where(Note.lead_id == lead_id).order_by(Note.created_at.desc()))
    return {
        **_lead_row(lead),
        "calls": [{
            "id": c.id, "channel": c.channel, "status": c.status, "started_at": c.started_at,
            "duration_seconds": c.duration_seconds, "language": c.language, "outcome": c.outcome,
            "summary": c.summary, "sentiment": c.sentiment_score, "sentiment_trend": c.sentiment_trend,
            "bant_score": c.bant_score, "objections": c.objections, "buying_signals": c.buying_signals,
            "next_action": c.next_action, "follow_up_email": c.follow_up_email, "metrics": c.metrics,
            "turns": by_call.get(c.id, []),
        } for c in calls],
        "appointments": [{"start_at": a.start_at, "status": a.status, "meeting_url": a.meeting_url} for a in appointments],
        "tasks": [{"title": t.title, "kind": t.kind, "status": t.status, "note": t.payload.get("note")} for t in tasks],
        "notes": [{"body": n.body, "author": n.author, "created_at": n.created_at} for n in notes],
    }


@router.get("/stats")
async def stats(tenant_id: uuid.UUID = Depends(current_tenant_id), db: AsyncSession = Depends(get_session)) -> dict:
    calls = await db.scalar(select(func.count()).where(Call.tenant_id == tenant_id))
    demos = await db.scalar(select(func.count()).where(Appointment.tenant_id == tenant_id, Appointment.status != "cancelled"))
    avg_score = await db.scalar(select(func.avg(Lead.bant_score)).where(Lead.tenant_id == tenant_id))
    first_word = cast(CallTurn.latency["first_speech_ms"].astext, Float)
    avg_latency = await db.scalar(
        select(func.avg(first_word)).where(CallTurn.tenant_id == tenant_id, CallTurn.role == "agent",
                                           CallTurn.latency["first_speech_ms"].astext.is_not(None))
    )
    stages = dict((await db.execute(
        select(Lead.stage, func.count()).where(Lead.tenant_id == tenant_id).group_by(Lead.stage)
    )).all())
    return {
        "calls": calls, "demos_booked": demos,
        "avg_bant_score": round(avg_score) if avg_score is not None else None,
        "avg_first_word_ms": round(avg_latency) if avg_latency is not None else None,
        "stages": stages,
    }
