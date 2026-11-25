import math

import pytest

from app.models import EMBEDDING_DIM
from app.rag.embeddings import HashEmbedder, pad


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


async def test_hash_embedder_shape_and_determinism():
    first, again = await HashEmbedder().embed(["GST invoicing", "GST invoicing"])
    assert len(first) == EMBEDDING_DIM
    assert first == again


async def test_hash_embedder_ranks_word_overlap_higher():
    query, related, unrelated = await HashEmbedder().embed(
        ["Tally migration", "Can I migrate from Tally? Tally migration is free", "Support hours are 9 to 8"]
    )
    assert cosine(query, related) > cosine(query, unrelated)


def test_zero_padding_preserves_cosine():
    a, b = [0.3, -0.1, 0.7], [0.2, 0.4, 0.5]
    assert len(pad(a)) == EMBEDDING_DIM
    assert cosine(pad(a), pad(b)) == pytest.approx(cosine(a, b))


def test_pad_rejects_oversized_vectors():
    with pytest.raises(ValueError):
        pad([0.0] * (EMBEDDING_DIM + 1))
