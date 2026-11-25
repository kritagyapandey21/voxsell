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
# Weighted RRF, tuned with scripts/eval_retrieval.py (rerun it before changing these).
# With the local multilingual embedder: keyword 0.8 -> hit@3 93%, keyword 1.2 -> 87%.
# The vector side is the stronger signal once embeddings are real. (1.2 was tuned for
# the weak offline hash embedder.)
VECTOR_WEIGHT, KEYWORD_WEIGHT = 1.0, 0.8
# Full-text rank weights for heading (A) vs body (D) terms; see migration 0003.
# 0.1 = no boost. The eval showed no effect with real embeddings; it helps only the hash
# embedder (offline/CI). Kept because it's free and makes the weak path safer.
HEADING_WEIGHT = 1.0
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
    db: AsyncSession, tenant_id: uuid.UUID, query: str, embedder: Embedder, k: int = 4,
    keyword_weight: float = KEYWORD_WEIGHT, heading_weight: float = HEADING_WEIGHT,
) -> list[SearchHit]:
    """The weight arguments exist for the retrieval eval; callers use the tuned defaults."""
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
        # ts_rank_cd weights are {D, C, B, A}; body terms are D, heading terms A.
        weights = literal_column(f"'{{0.1, 0.2, 0.4, {float(heading_weight)}}}'::float4[]")
        keyword_ids = list((await db.scalars(
            select(KbChunk.id)
            .where(KbChunk.tenant_id == tenant_id, KbChunk.search_vector.op("@@")(tsquery))
            .order_by(func.ts_rank_cd(weights, KbChunk.search_vector, tsquery).desc())
            .limit(CANDIDATES)
        )).all())

    scores: dict[uuid.UUID, float] = defaultdict(float)
    for rank, row in enumerate(vector_rows):
        if 1 - row.distance >= MIN_SIMILARITY or row.id in keyword_ids:
            scores[row.id] += VECTOR_WEIGHT / (RRF_K + rank + 1)
    for rank, chunk_id in enumerate(keyword_ids):
        scores[chunk_id] += keyword_weight / (RRF_K + rank + 1)

    top = sorted(scores, key=scores.get, reverse=True)[:k]
    if not top:
        return []
    chunks = {c.id: c for c in await db.scalars(select(KbChunk).where(KbChunk.id.in_(top)))}
    return [
        SearchHit(chunk_id=cid, source=chunks[cid].content.split("\n", 1)[0], content=chunks[cid].content, score=round(scores[cid], 4))
        for cid in top
    ]
