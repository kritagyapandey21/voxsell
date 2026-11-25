"""Knowledge base for RAG: documents, and chunks carrying both search indexes.

Each chunk is searchable two ways (hybrid search, Phase 1):
  * `embedding`: pgvector, HNSW index, cosine distance. Matches meaning.
  * `search_vector`: Postgres full-text (tsvector, GIN index). Matches exact terms
    like plan names, "GST", "Tally". Postgres computes it automatically.
"""
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin

# Fixed by the migration. OpenAI text-embedding-3-small is natively 1536, and
# Gemini embeddings can be requested at 1536 too.
EMBEDDING_DIM = 1536

SEARCH_VECTOR_SQL = (
    "setweight(to_tsvector('english', coalesce(heading, '')), 'A') || "
    "setweight(to_tsvector('english', content), 'D')"
)


class KbDocument(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "kb_documents"

    title: Mapped[str]
    source_type: Mapped[str]  # md | pdf | url
    source_uri: Mapped[str]
    checksum: Mapped[str]  # sha256 of content: re-ingesting an unchanged doc is a no-op
    # Which model embedded this doc's chunks (e.g. "openai:text-embedding-3-small").
    # Retrieval only searches chunks from the active model, since vectors from different models can't be compared.
    embedding_model: Mapped[str]
    status: Mapped[str] = mapped_column(default="ready")  # processing | ready | failed
    chunk_count: Mapped[int] = mapped_column(default=0)


class KbChunk(IdMixin, TenantMixin, Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index"),
        Index(
            "ix_kb_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_kb_chunks_search_vector", "search_vector", postgresql_using="gin"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kb_documents.id", ondelete="CASCADE"))
    chunk_index: Mapped[int]
    heading: Mapped[str | None]  # section heading, shown in citations
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    # 'english' config, chosen over 'simple' by testing against the real KB: stemming
    # matches "price"->"Pricing" and "integration"->"integrations". The real Hinglish fix
    # is on the query side: the retriever ORs the terms, so filler words like
    # "kitna ... hai" can't veto a match (AND semantics returned 0 hits for every Hinglish query).
    # Heading terms get weight A, body terms D: "Growth plan" in a section title outranks
    # a passing mention of "plan" in some FAQ answer (migration 0003).
    search_vector: Mapped[str | None] = mapped_column(TSVECTOR, Computed(SEARCH_VECTOR_SQL, persisted=True))
