"""Record which embedding model produced each KB document's vectors.

Existing rows get 'legacy'. That matches no active model, so those docs are
simply re-ingested.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("kb_documents", sa.Column("embedding_model", sa.String(), nullable=False, server_default="legacy"))
    op.alter_column("kb_documents", "embedding_model", server_default=None)  # app always sets it


def downgrade() -> None:
    op.drop_column("kb_documents", "embedding_model")
