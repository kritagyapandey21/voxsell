"""Long-term memory: what we know about the lead before the call starts.

Loaded once at call start from the CRM (profile, notes, past call summaries)
and rendered into the system prompt. It's plain data, not ORM objects, so
nothing lazy-loads mid-call.
"""
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Call, Lead, Note, Tenant

MAX_NOTES = 5
MAX_PAST_CALLS = 3


@dataclass
class LeadContext:
    first_name: str
    full_name: str
    company: str | None
    job_title: str | None
    company_size: int | None
    industry: str | None
    stage: str
    language: str
    bant: dict
    timezone: str
    tenant_profile: dict
    notes: list[str] = field(default_factory=list)
    past_calls: list[str] = field(default_factory=list)

    @property
    def is_returning(self) -> bool:
        return bool(self.notes or self.past_calls)


async def load_lead_context(db: AsyncSession, tenant_id: uuid.UUID, lead_id: uuid.UUID) -> LeadContext:
    lead = await db.scalar(select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id))
    if lead is None:
        raise LookupError(f"lead {lead_id} not found for tenant {tenant_id}")
    tenant = await db.get(Tenant, tenant_id)
    notes = await db.scalars(
        select(Note.body).where(Note.lead_id == lead_id).order_by(Note.created_at.desc()).limit(MAX_NOTES)
    )
    summaries = await db.scalars(
        select(Call.summary)
        .where(Call.lead_id == lead_id, Call.summary.is_not(None))
        .order_by(Call.started_at.desc())
        .limit(MAX_PAST_CALLS)
    )
    return LeadContext(
        first_name=lead.first_name, full_name=lead.full_name, company=lead.company, job_title=lead.job_title,
        company_size=lead.company_size, industry=lead.industry, stage=lead.stage, language=lead.language,
        bant=dict(lead.bant or {}), timezone=tenant.timezone, tenant_profile=dict(tenant.profile),
        notes=list(notes), past_calls=list(summaries),
    )


def render_lead_context(ctx: LeadContext) -> str:
    """Bullet list injected into the system prompt."""
    role = f"{ctx.job_title} at {ctx.company}" if ctx.job_title else ctx.company or "unknown company"
    size = f", {ctx.company_size} employees" if ctx.company_size else ""
    lines = [
        f"- {ctx.full_name}, {role}{size}{', ' + ctx.industry if ctx.industry else ''}",
        f"- CRM stage: {ctx.stage}; preferred language: {ctx.language}",
    ]
    if ctx.notes:
        lines.append("- Notes from earlier conversations (refer to them naturally):")
        lines += [f"  - {note}" for note in ctx.notes]
    if ctx.past_calls:
        lines.append("- Previous call summaries:")
        lines += [f"  - {summary}" for summary in ctx.past_calls]
    if not ctx.is_returning:
        lines.append("- First conversation with this lead.")
    return "\n".join(lines)
