"""CRM entities: leads, contacts, deals, notes, tasks.

Design: the *lead* is the person the agent talks to, and `lead.stage` drives the
pipeline kanban. A *deal* records the commercial opportunity (plan, amount)
once a lead is qualified. *Contacts* are other stakeholders the lead mentions
("my CFO signs off"). That mention is captured by BANT authority extraction.
"""
import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin


class LeadStage(StrEnum):
    NEW = "new"
    CONTACTED = "contacted"
    QUALIFIED = "qualified"
    DEMO_BOOKED = "demo_booked"
    NURTURE = "nurture"
    UNQUALIFIED = "unqualified"
    WON = "won"
    LOST = "lost"


class Lead(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "leads"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email"),
        Index("ix_leads_tenant_stage", "tenant_id", "stage"),  # kanban query
    )

    first_name: Mapped[str]
    last_name: Mapped[str] = mapped_column(default="")
    email: Mapped[str | None]
    phone: Mapped[str | None]
    company: Mapped[str | None]
    job_title: Mapped[str | None]
    company_size: Mapped[int | None]
    industry: Mapped[str | None]
    source: Mapped[str] = mapped_column(default="web_form")  # web_form | inbound_call | csv_import | referral
    stage: Mapped[str] = mapped_column(default=LeadStage.NEW)
    language: Mapped[str] = mapped_column(default="en")  # en | hi | hinglish, updated after each call
    bant: Mapped[dict] = mapped_column(JSONB, default=dict)  # latest extracted BANT fields
    bant_score: Mapped[int | None]  # 0-100
    sentiment: Mapped[float | None]  # last call's overall sentiment, -1..1
    next_action: Mapped[str | None] = mapped_column(Text)
    # Captured from the form checkbox; checked before any outbound call (TCPA / India DND).
    consent_to_call: Mapped[bool] = mapped_column(default=True)
    last_contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    notes: Mapped[list["Note"]] = relationship(back_populates="lead", order_by="Note.created_at")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class Contact(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "contacts"

    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    full_name: Mapped[str]
    email: Mapped[str | None]
    phone: Mapped[str | None]
    role: Mapped[str | None]
    is_decision_maker: Mapped[bool] = mapped_column(default=False)


class Deal(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "deals"

    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    plan: Mapped[str | None]
    amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))  # annual contract value
    currency: Mapped[str] = mapped_column(default="INR")
    status: Mapped[str] = mapped_column(default="open")  # open | won | lost


class Note(IdMixin, TenantMixin, TimestampMixin, Base):
    """Free-text notes. These form the lead's long-term memory, loaded at call start."""

    __tablename__ = "notes"

    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    call_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("calls.id", ondelete="SET NULL"))
    author: Mapped[str] = mapped_column(default="ai")  # "ai" or a user's email
    body: Mapped[str] = mapped_column(Text)

    lead: Mapped[Lead] = relationship(back_populates="notes")


class Task(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "tasks"

    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    kind: Mapped[str] = mapped_column(default="follow_up")  # follow_up_email | call_back | send_proposal
    status: Mapped[str] = mapped_column(default="open")  # open | done
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)  # e.g. the drafted email
