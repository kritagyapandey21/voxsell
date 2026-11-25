"""Hybrid retrieval: vector (meaning) + keyword (exact terms), fused with RRF.

Why hybrid: vectors catch paraphrases ("what does it cost" ~ "pricing"); keywords
catch exact tokens that embeddings blur (plan names, "GST", "Tally").
Reciprocal Rank Fusion merges the two ranked lists without having to calibrate
their incompatible scores: score = sum(weight / (60 + rank)).

Every query is tenant-scoped, and the vector side only searches chunks embedded
by the active model (vectors from different models can't be compared).
"""
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import KbChunk, KbDocument
from app.rag.embeddings import Embedder

RRF_K = 60
# Weighted RRF. Keyword matches get a slight edge: exact business terms (plan names,
# "Tally", "GST") are where a wrong answer costs most. Equal weights produced exact ties
# (rank 1 + rank 2 on both lists) that were broken arbitrarily.
VECTOR_WEIGHT, KEYWORD_WEIGHT = 1.0, 1.2
CANDIDATES = 20  # per retriever, before fusion
MIN_SIMILARITY = 0.25  # vector-only hits below this are noise: lets "found: false" happen
TERMS = re.compile(r"[^\W_]+")


@dataclass
class SearchHit:
    chunk_id: uuid.UUID
    source: str  # "CloudBooks Pricing > Growth plan: ₹2,999 per month", shown as a citation
    content: str
    score: float


def keyword_query(query: str) -> str | None:
    """OR the terms together. AND semantics returned 0 hits for every Hinglish query
    we tested, because filler words like 'kitna' / 'hai' never appear in the docs."""
    terms = TERMS.findall(query.lower())
    return " | ".join(terms) if terms else None


async def hybrid_search(
    db: AsyncSession, tenant_id: uuid.UUID, query: str, embedder: Embedder, k: int = 4
) -> list[SearchHit]:
    [query_vector] = await embedder.embed([query])
    distance = KbChunk.embedding.cosine_distance(query_vector)
    vector_rows = (await db.execute(
        select(KbChunk.id, distance.label("distance"))
        .join(KbDocument, KbDocument.id == KbChunk.document_id)
        .where(KbChunk.tenant_id == tenant_id, KbDocument.embedding_model == embedder.model_id)
        .order_by(distance)
        .limit(CANDIDATES)
    )).all()

    keyword_ids: list[uuid.UUID] = []
    if or_query := keyword_query(query):
        tsquery = func.to_tsquery(literal_column("'english'::regconfig"), or_query)
        keyword_ids = list((await db.scalars(
            select(KbChunk.id)
            .where(KbChunk.tenant_id == tenant_id, KbChunk.search_vector.op("@@")(tsquery))
            .order_by(func.ts_rank_cd(KbChunk.search_vector, tsquery).desc())
            .limit(CANDIDATES)
        )).all())

    scores: dict[uuid.UUID, float] = defaultdict(float)
    for rank, row in enumerate(vector_rows):
        if 1 - row.distance >= MIN_SIMILARITY or row.id in keyword_ids:
            scores[row.id] += VECTOR_WEIGHT / (RRF_K + rank + 1)
    for rank, chunk_id in enumerate(keyword_ids):
        scores[chunk_id] += KEYWORD_WEIGHT / (RRF_K + rank + 1)

    top = sorted(scores, key=scores.get, reverse=True)[:k]
    if not top:
        return []
    chunks = {c.id: c for c in await db.scalars(select(KbChunk).where(KbChunk.id.in_(top)))}
    return [
        SearchHit(chunk_id=cid, source=chunks[cid].content.split("\n", 1)[0], content=chunks[cid].content, score=round(scores[cid], 4))
        for cid in top
    ]
