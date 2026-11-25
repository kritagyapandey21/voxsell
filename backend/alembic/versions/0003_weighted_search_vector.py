"""Weight heading terms above body terms in kb_chunks.search_vector.

Why: plain to_tsvector(content) ranked "Growth plan", "Business plan" and the CA
program FAQ equally (0.2) for "What does the Growth plan cost?". With setweight,
a match in the section heading (weight A) beats a passing mention (weight D).

Postgres can't alter a generated column's expression, so we drop and re-add it.
Values are recomputed automatically from existing rows; no re-embedding needed.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-26
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TSVECTOR

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

WEIGHTED = (
    "setweight(to_tsvector('english', coalesce(heading, '')), 'A') || "
    "setweight(to_tsvector('english', content), 'D')"
)
PLAIN = "to_tsvector('english', content)"


def _replace_search_vector(expression: str) -> None:
    op.drop_index("ix_kb_chunks_search_vector", table_name="kb_chunks")
    op.drop_column("kb_chunks", "search_vector")
    op.add_column("kb_chunks", sa.Column("search_vector", TSVECTOR, sa.Computed(expression, persisted=True)))
    op.create_index("ix_kb_chunks_search_vector", "kb_chunks", ["search_vector"], postgresql_using="gin")


def upgrade() -> None:
    _replace_search_vector(WEIGHTED)


def downgrade() -> None:
    _replace_search_vector(PLAIN)
