"""Embedding providers behind one interface. Switch with EMBEDDING_PROVIDER.

| provider | default model                          | native dim | stored in vector(1536) as      |
|----------|----------------------------------------|------------|--------------------------------|
| openai   | text-embedding-3-small                 | 1536       | as-is                          |
| openai   | text-embedding-3-large                 | 3072       | API returns 1536 (`dimensions`)|
| local    | paraphrase-multilingual-MiniLM-L12-v2  | 384        | zero-padded to 1536 (default)  |
| hash     | feature hashing (offline tests)        | 1536       | as-is                          |

Default is `local`: free, offline, handles Hindi, and at ~10-30 ms per query on CPU it's
faster than a network round-trip to an embeddings API. That matters inside the voice
latency budget.

Why zero-padding is safe: appended zeros change neither dot products nor vector
norms, so cosine similarity is identical to the unpadded vectors.

What is NOT safe: mixing models. Vectors from different models live in
different spaces. Every document records `embedding_model`, retrieval only
searches chunks from the active model, and switching provider means re-ingesting
the KB. The column stays 1536, so no migration is needed.
"""
import asyncio
import hashlib
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.knowledge import EMBEDDING_DIM

log = get_logger(__name__)
MODEL_CACHE = Path(__file__).resolve().parents[2] / ".cache" / "fastembed"

DEFAULT_MODELS = {
    "openai": "text-embedding-3-small",
    "local": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",  # 50+ languages incl. Hindi
    "hash": "v2",
}


class Embedder(Protocol):
    model_id: str  # e.g. "openai:text-embedding-3-small"; stored on kb_documents.embedding_model

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


def pad(vector: list[float], dim: int = EMBEDDING_DIM) -> list[float]:
    if len(vector) > dim:
        raise ValueError(f"embedding has {len(vector)} dims; the column holds {dim}")
    return list(vector) + [0.0] * (dim - len(vector))


class OpenAIEmbedder:
    def __init__(self, model: str, api_key: str):
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=api_key)
        self._model = model
        self.model_id = f"openai:{model}"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # `dimensions` lets text-embedding-3-large return 1536 dims (Matryoshka truncation).
        response = await self._client.embeddings.create(model=self._model, input=texts, dimensions=EMBEDDING_DIM)
        return [item.embedding for item in response.data]


class LocalEmbedder:
    """CPU, free, offline, multilingual (incl. Hindi). Uses fastembed = ONNX Runtime, not
    PyTorch: about a tenth of the install size, same model weights. Downloads the model once
    (~220 MB) into backend/.cache, which Docker bind-mounts so it survives image rebuilds.
    """

    def __init__(self, model: str):
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=model, cache_dir=str(MODEL_CACHE))
        self.model_id = f"local:{model}"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # embed() is CPU-bound and blocking: run it off the event loop.
        vectors = await asyncio.to_thread(lambda: list(self._model.embed(texts)))
        return [pad(vector.tolist()) for vector in vectors]


class HashEmbedder:
    """Deterministic bag-of-words feature hashing: no network, no cost.

    Captures word overlap, not meaning. It's there to test the retrieval plumbing
    in CI, not to judge answer quality.
    """

    model_id = "hash:v2"  # v2 drops stopwords; bumping the id makes the KB re-embed

    # Without this, "what / does / the" dominate similarity and every question
    # looks alike. Real embedding models learn this; a hash needs to be told.
    STOPWORDS = frozenset(
        "a an the is are was be do does did would could can will what which who how when where why "
        "i me my we us our you your it its this that of for to in on at by with and or so about from".split()
    )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    @classmethod
    def _embed_one(cls, text: str) -> list[float]:
        vector = [0.0] * EMBEDDING_DIM
        for token in re.findall(r"\w+", text.lower()):
            if token in cls.STOPWORDS:
                continue
            bucket = int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "big")
            vector[bucket % EMBEDDING_DIM] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


@lru_cache
def get_embedder() -> Embedder:
    settings = get_settings()
    provider = settings.embedding_provider
    if provider == "openai" and not settings.openai_api_key:
        # Same graceful fallback as the LLM: keep working, say why in the logs.
        log.warning("embeddings.no_api_key_fallback_to_hash")
        provider = "hash"
    model = settings.embedding_model or DEFAULT_MODELS[provider]
    if provider == "openai":
        return OpenAIEmbedder(model, settings.openai_api_key)
    if provider == "local":
        return LocalEmbedder(model)
    return HashEmbedder()
