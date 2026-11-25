"""Post-call pipeline: transcript -> summary, sentiment, score, next action, follow-up email.

One LLM call with JSON output, validated by Pydantic. Results are written to the
call AND the lead, plus a Note (the summary becomes long-term memory: the next call's
system prompt includes it). If the LLM is unavailable or returns bad JSON, a
deterministic fallback still fills the CRM, so an analysis never silently goes missing.

Runs as a FastAPI BackgroundTask in the MVP; production moves it to an arq/Celery
queue so analysis load never competes with live calls.
"""
import json
import re
import uuid

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from app.agent.llm import get_llm
from app.agent.prompts import load_prompt
from app.agent.qualification import BANT, hybrid_score
from app.core.db import SessionLocal
from app.core.logging import get_logger
from app.models import Appointment, Call, CallStatus, CallTurn, Lead, Note, Tenant

log = get_logger(__name__)


class CallAnalysis(BaseModel):
    summary: str
    sentiment: float = Field(ge=-1, le=1)
    sentiment_trend: list[float] = []
    fit_score: int = Field(ge=0, le=100)
    objections: list[str] = []
    buying_signals: list[str] = []
    next_action: str
    follow_up_email: str


def _parse(content: str) -> CallAnalysis:
    match = re.search(r"\{.*\}", content or "", re.S)  # tolerate prose or ``` fences around the JSON
    return CallAnalysis.model_validate(json.loads(match.group(0) if match else content))


def _fallback(lead: Lead, call: Call, booked: bool) -> CallAnalysis:
    """Deterministic analysis for when there's no LLM (mock mode) or it failed."""
    objections = [o.get("kind", "other") for o in call.objections or []]
    return CallAnalysis(
        summary=f"Call with {lead.full_name} ({lead.company}). "
                f"{'Demo booked.' if booked else 'No demo booked.'} Objections: {', '.join(objections) or 'none'}.",
        sentiment=0.3 if booked else (-0.2 if objections else 0.0),
        fit_score=call.bant_score or 0,
        objections=objections,
        next_action="Run the booked demo." if booked else "Send follow-up email and call back in a week.",
        follow_up_email=f"Subject: Thanks for your time, {lead.first_name}\n\nHi {lead.first_name},\n\n"
                        f"Thanks for speaking with us about CloudBooks. "
                        f"{'Looking forward to the demo.' if booked else 'Happy to answer any questions.'}\n\nBest,\nAria",
    )


async def analyze_call(call_id: uuid.UUID) -> None:
    async with SessionLocal() as db:
        call = await db.get(Call, call_id)
        lead = await db.get(Lead, call.lead_id)
        tenant = await db.get(Tenant, call.tenant_id)
        turns = (await db.scalars(
            select(CallTurn).where(CallTurn.call_id == call_id, CallTurn.role != "tool").order_by(CallTurn.seq)
        )).all()
        appointment = await db.scalar(select(Appointment).where(Appointment.call_id == call_id))

        prompt = load_prompt("post_call")
        llm = get_llm()
        analysis = None
        if llm.name != "mock":
            transcript = "\n".join(f"{'AGENT' if t.role == 'agent' else 'LEAD'}: {t.text}" for t in turns)
            messages = [
                {"role": "system", "content": prompt["system"].format(**tenant.profile)},
                {"role": "user", "content": prompt["user"].format(
                    lead_name=lead.full_name, lead_role=f"{lead.job_title} at {lead.company}",
                    appointment=str(appointment.start_at) if appointment else "no",
                    bant=json.dumps(call.bant, ensure_ascii=False), transcript=transcript,
                )},
            ]
            for attempt in (1, 2):  # one retry on malformed JSON
                try:
                    analysis = _parse((await llm.complete(messages, tools=[])).content)
                    break
                except (ValueError, ValidationError, AttributeError) as exc:
                    log.warning("post_call.bad_json", extra={"data": {"attempt": attempt, "error": str(exc)[:200]}})
                except Exception:
                    log.exception("post_call.llm_failed")
                    break
        analysis = analysis or _fallback(lead, call, appointment is not None)

        # Hybrid score: 70% deterministic BANT rules + 30% the LLM's fit judgement.
        score = hybrid_score(BANT(**call.bant), analysis.fit_score)
        call.summary, call.sentiment_score, call.sentiment_trend = analysis.summary, analysis.sentiment, analysis.sentiment_trend
        call.objections = call.objections or [{"kind": "other", "detail": o} for o in analysis.objections]
        call.buying_signals, call.next_action = analysis.buying_signals, analysis.next_action
        call.follow_up_email, call.bant_score, call.status = analysis.follow_up_email, score, CallStatus.ANALYZED
        lead.bant_score, lead.sentiment, lead.next_action = score, analysis.sentiment, analysis.next_action
        db.add(Note(tenant_id=call.tenant_id, lead_id=lead.id, call_id=call.id, author="ai", body=analysis.summary))
        await db.commit()
    log.info("post_call.done", extra={"data": {"call_id": str(call_id), "score": score, "sentiment": analysis.sentiment}})
