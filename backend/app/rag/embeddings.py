"""Embedding providers behind one interface. Switch with EMBEDDING_PROVIDER.

| provider | default model                          | native dim | stored in vector(1536) as      |
|----------|----------------------------------------|------------|--------------------------------|
| openai   | text-embedding-3-small                 | 1536       | as-is                          |
| openai   | text-embedding-3-large                 | 3072       | API returns 1536 (`dimensions`)|
| local    | paraphrase-multilingual-MiniLM-L12-v2  | 384        | zero-padded to 1536            |
| hash     | feature hashing (offline tests)        | 1536       | as-is                          |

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
from typing import Protocol

from app.core.config import get_settings
from app.models.knowledge import EMBEDDING_DIM

DEFAULT_MODELS = {
    "openai": "text-embedding-3-small",
    "local": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",  # 50+ languages incl. Hindi
    "hash": "v1",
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
    """Runs on CPU, free, works offline. Needs `pip install -r requirements-local.txt`."""

    def __init__(self, model: str):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError("Local embeddings need: pip install -r requirements-local.txt") from exc
        self._model = SentenceTransformer(model)
        self.model_id = f"local:{model}"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # encode() is CPU-bound and blocking: run it off the event loop.
        vectors = await asyncio.to_thread(self._model.encode, texts, normalize_embeddings=True)
        return [pad(vector.tolist()) for vector in vectors]


class HashEmbedder:
    """Deterministic bag-of-words feature hashing: no network, no cost.

    Captures word overlap, not meaning. It's there to test the retrieval plumbing
    in CI, not to judge answer quality.
    """

    model_id = "hash:v1"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    @staticmethod
    def _embed_one(text: str) -> list[float]:
        vector = [0.0] * EMBEDDING_DIM
        for token in re.findall(r"\w+", text.lower()):
            bucket = int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "big")
            vector[bucket % EMBEDDING_DIM] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


@lru_cache
def get_embedder() -> Embedder:
    settings = get_settings()
    model = settings.embedding_model or DEFAULT_MODELS[settings.embedding_provider]
    if settings.embedding_provider == "openai":
        return OpenAIEmbedder(model, settings.openai_api_key)
    if settings.embedding_provider == "local":
        return LocalEmbedder(model)
    return HashEmbedder()
