"""Calls and their individual turns.

Turns get their own table (not one big JSON blob on the call) because:
  * the voice loop appends turns during the call without rewriting a row,
  * analytics can query per-turn latency and sentiment with plain SQL.
"""
import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin


class CallStatus(StrEnum):
    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"  # call ended; post-call pipeline may still be running
    ANALYZED = "analyzed"    # post-call pipeline finished
    FAILED = "failed"


class Call(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "calls"
    __table_args__ = (Index("ix_calls_tenant_started", "tenant_id", "started_at"),)  # calls/day chart

    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    direction: Mapped[str] = mapped_column(default="outbound")  # outbound | inbound
    channel: Mapped[str] = mapped_column(default="web")  # web | phone | simulation
    status: Mapped[str] = mapped_column(default=CallStatus.QUEUED)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[int | None]
    language: Mapped[str | None]
    recording_url: Mapped[str | None]

    # --- Filled by the post-call pipeline (Phase 3) ---
    summary: Mapped[str | None] = mapped_column(Text)
    sentiment_score: Mapped[float | None]  # overall, -1..1
    sentiment_trend: Mapped[list] = mapped_column(JSONB, default=list)  # per-user-turn scores
    bant: Mapped[dict] = mapped_column(JSONB, default=dict)
    bant_score: Mapped[int | None]
    objections: Mapped[list] = mapped_column(JSONB, default=list)
    buying_signals: Mapped[list] = mapped_column(JSONB, default=list)
    outcome: Mapped[str | None]  # demo_booked | qualified | callback | not_interested
    next_action: Mapped[str | None] = mapped_column(Text)
    follow_up_email: Mapped[str | None] = mapped_column(Text)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    metrics: Mapped[dict] = mapped_column(JSONB, default=dict)  # latency p50/p95, token counts

    turns: Mapped[list["CallTurn"]] = relationship(order_by="CallTurn.seq", cascade="all, delete-orphan")


class CallTurn(IdMixin, TenantMixin, Base):
    __tablename__ = "call_turns"
    # (call_id, seq) is unique, and that index also serves "all turns of a call".
    __table_args__ = (UniqueConstraint("call_id", "seq"),)

    call_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("calls.id", ondelete="CASCADE"))
    seq: Mapped[int]
    role: Mapped[str]  # user | agent | tool
    text: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None]
    sentiment: Mapped[float | None]
    interrupted: Mapped[bool] = mapped_column(default=False)  # agent turn cut off by barge-in
    latency: Mapped[dict] = mapped_column(JSONB, default=dict)  # stt_ms, llm_ttft_ms, tts_ttfb_ms
    citations: Mapped[list] = mapped_column(JSONB, default=list)  # KB chunk ids used for this answer
    tool_name: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
