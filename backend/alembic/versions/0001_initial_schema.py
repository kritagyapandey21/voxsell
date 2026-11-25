"""Initial schema: tenants, users, CRM, calls, booking, knowledge base.

Written by hand (not `create_all`) so this revision never changes when models
evolve. Later schema changes go in new revisions. Constraint names follow
the naming convention in app/models/base.py.

Revision ID: 0001
Revises:
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

EMBEDDING_DIM = 1536
TS = sa.DateTime(timezone=True)


# --- helpers keep each table definition short and consistent ---------------
def fk(table: str, column: str, ref: str, ondelete: str = "CASCADE", nullable: bool = False) -> sa.Column:
    return sa.Column(
        column, sa.Uuid(),
        sa.ForeignKey(f"{ref}.id", name=f"fk_{table}_{column}_{ref}", ondelete=ondelete),
        nullable=nullable,
    )


def base_columns(table: str, *, tenant: bool = True, timestamps: bool = True) -> list:
    cols: list = [sa.Column("id", sa.Uuid(), nullable=False)]
    if tenant:
        cols.append(fk(table, "tenant_id", "tenants"))
    if timestamps:
        cols += [
            sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        ]
    cols.append(sa.PrimaryKeyConstraint("id", name=f"pk_{table}"))
    return cols


def col(name: str, type_=sa.String(), nullable: bool = False) -> sa.Column:
    return sa.Column(name, type_, nullable=nullable)


def opt(name: str, type_=sa.String()) -> sa.Column:
    return sa.Column(name, type_, nullable=True)


def tenant_index(table: str) -> None:
    op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])


# ---------------------------------------------------------------------------
def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "tenants", *base_columns("tenants", tenant=False),
        col("name"), col("slug"), col("timezone"), col("profile", JSONB),
        sa.UniqueConstraint("slug", name="uq_tenants_slug"),
    )

    op.create_table(
        "users", *base_columns("users"),
        col("email"), col("full_name"), col("password_hash"), col("role"),
        sa.UniqueConstraint("tenant_id", "email", name="uq_users_tenant_id_email"),
    )
    tenant_index("users")

    op.create_table(
        "leads", *base_columns("leads"),
        col("first_name"), col("last_name"), opt("email"), opt("phone"), opt("company"),
        opt("job_title"), opt("company_size", sa.Integer()), opt("industry"),
        col("source"), col("stage"), col("language"), col("bant", JSONB),
        opt("bant_score", sa.Integer()), opt("sentiment", sa.Double()), opt("next_action", sa.Text()),
        col("consent_to_call", sa.Boolean()), opt("last_contacted_at", TS),
        sa.UniqueConstraint("tenant_id", "email", name="uq_leads_tenant_id_email"),
    )
    tenant_index("leads")
    op.create_index("ix_leads_tenant_stage", "leads", ["tenant_id", "stage"])

    op.create_table(
        "contacts", *base_columns("contacts"), fk("contacts", "lead_id", "leads"),
        col("full_name"), opt("email"), opt("phone"), opt("role"), col("is_decision_maker", sa.Boolean()),
    )
    op.create_table(
        "deals", *base_columns("deals"), fk("deals", "lead_id", "leads"),
        col("title"), opt("plan"), opt("amount", sa.Numeric(12, 2)), col("currency"), col("status"),
    )
    op.create_table(
        "tasks", *base_columns("tasks"), fk("tasks", "lead_id", "leads"),
        col("title"), col("kind"), col("status"), opt("due_at", TS), col("payload", JSONB),
    )
    for table in ("contacts", "deals", "tasks"):
        tenant_index(table)
        op.create_index(f"ix_{table}_lead_id", table, ["lead_id"])

    op.create_table(
        "calls", *base_columns("calls"), fk("calls", "lead_id", "leads"),
        col("direction"), col("channel"), col("status"), opt("started_at", TS), opt("ended_at", TS),
        opt("duration_seconds", sa.Integer()), opt("language"), opt("recording_url"),
        opt("summary", sa.Text()), opt("sentiment_score", sa.Double()), col("sentiment_trend", JSONB),
        col("bant", JSONB), opt("bant_score", sa.Integer()), col("objections", JSONB),
        col("buying_signals", JSONB), opt("outcome"), opt("next_action", sa.Text()),
        opt("follow_up_email", sa.Text()), opt("cost_usd", sa.Numeric(10, 4)), col("metrics", JSONB),
    )
    tenant_index("calls")
    op.create_index("ix_calls_lead_id", "calls", ["lead_id"])
    op.create_index("ix_calls_tenant_started", "calls", ["tenant_id", "started_at"])

    op.create_table(
        "call_turns", *base_columns("call_turns", timestamps=False), fk("call_turns", "call_id", "calls"),
        col("seq", sa.Integer()), col("role"), col("text", sa.Text()), opt("language"),
        opt("sentiment", sa.Double()), col("interrupted", sa.Boolean()), col("latency", JSONB),
        col("citations", JSONB), opt("tool_name"),
        sa.Column("created_at", TS, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("call_id", "seq", name="uq_call_turns_call_id_seq"),
    )
    tenant_index("call_turns")

    op.create_table(
        "notes", *base_columns("notes"), fk("notes", "lead_id", "leads"),
        fk("notes", "call_id", "calls", ondelete="SET NULL", nullable=True),
        col("author"), col("body", sa.Text()),
    )
    tenant_index("notes")
    op.create_index("ix_notes_lead_id", "notes", ["lead_id"])

    op.create_table(
        "availability_slots", *base_columns("availability_slots", timestamps=False),
        col("rep_name"), col("start_at", TS), col("end_at", TS), col("is_booked", sa.Boolean()),
        sa.UniqueConstraint(
            "tenant_id", "rep_name", "start_at", name="uq_availability_slots_tenant_id_rep_name_start_at"
        ),
    )
    tenant_index("availability_slots")
    op.create_index("ix_slots_tenant_start", "availability_slots", ["tenant_id", "start_at"])

    op.create_table(
        "appointments", *base_columns("appointments"), fk("appointments", "lead_id", "leads"),
        fk("appointments", "slot_id", "availability_slots"),
        fk("appointments", "call_id", "calls", ondelete="SET NULL", nullable=True),
        col("start_at", TS), col("end_at", TS), col("status"), opt("meeting_url"),
        col("calendar_provider"), opt("external_ref"),
    )
    tenant_index("appointments")
    op.create_index("ix_appointments_lead_id", "appointments", ["lead_id"])
    # Only one active (non-cancelled) appointment per slot: DB-level double-booking guard.
    op.create_index(
        "uq_appointments_active_slot", "appointments", ["slot_id"],
        unique=True, postgresql_where=sa.text("status <> 'cancelled'"),
    )

    op.create_table(
        "kb_documents", *base_columns("kb_documents"),
        col("title"), col("source_type"), col("source_uri"), col("checksum"), col("status"),
        col("chunk_count", sa.Integer()),
    )
    tenant_index("kb_documents")

    op.create_table(
        "kb_chunks", *base_columns("kb_chunks", timestamps=False), fk("kb_chunks", "document_id", "kb_documents"),
        col("chunk_index", sa.Integer()), opt("heading"), col("content", sa.Text()),
        col("embedding", Vector(EMBEDDING_DIM)),
        sa.Column("search_vector", TSVECTOR, sa.Computed("to_tsvector('english', content)", persisted=True)),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_kb_chunks_document_id_chunk_index"),
    )
    tenant_index("kb_chunks")
    op.create_index(
        "ix_kb_chunks_embedding", "kb_chunks", ["embedding"],
        postgresql_using="hnsw", postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index("ix_kb_chunks_search_vector", "kb_chunks", ["search_vector"], postgresql_using="gin")


def downgrade() -> None:
    for table in (
        "kb_chunks", "kb_documents", "appointments", "availability_slots", "notes",
        "call_turns", "calls", "tasks", "deals", "contacts", "leads", "users", "tenants",
    ):
        op.drop_table(table)
