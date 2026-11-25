"""Ingestion: source (MD / PDF / URL) -> text -> chunks -> embeddings -> pgvector.

CLI:  python -m app.rag.ingest --tenant cloudbooks data/kb/cloudbooks/*.md https://example.com/faq
"""
import argparse
import asyncio
import glob
import hashlib
import re
import uuid
from html.parser import HTMLParser
from pathlib import Path

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import KbChunk, KbDocument, Tenant
from app.rag.chunking import chunk_document
from app.rag.embeddings import Embedder, get_embedder

log = get_logger(__name__)
EMBED_BATCH = 64


class _HtmlToText(HTMLParser):
    """Stdlib HTML -> text. Headings become '## ' lines so the chunker splits on them."""

    SKIP = {"script", "style", "nav", "footer", "header", "noscript", "svg"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        self._in_title = tag == "title"
        if tag in ("h1", "h2", "h3"):
            self.parts.append("\n## ")
        elif tag in ("p", "li", "br", "div", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data.strip()
        elif not self._skip:
            self.parts.append(data)


def load_source(source: str) -> tuple[str, str, str]:
    """Return (title, source_type, text) for a file path or URL."""
    if source.startswith(("http://", "https://")):
        html = httpx.get(source, timeout=20, follow_redirects=True, headers={"User-Agent": "VoxSellBot/0.1"}).text
        parser = _HtmlToText()
        parser.feed(html)
        text = re.sub(r"[ \t]+", " ", "".join(parser.parts))
        return parser.title or source, "url", re.sub(r"\n\s*\n+", "\n\n", text).strip()
    path = Path(source)
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        text = "\n\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
        return path.stem.replace("_", " ").title(), "pdf", text
    text = path.read_text(encoding="utf-8")
    heading = re.search(r"^#\s+(.+)$", text, re.M)
    return (heading.group(1).strip() if heading else path.stem), "md", text


async def ingest_text(
    db: AsyncSession, tenant_id: uuid.UUID, *, title: str, source_type: str, source_uri: str, text: str, embedder: Embedder
) -> KbDocument:
    """Idempotent: the same content with the same embedding model is a no-op; changed content replaces the old version."""
    checksum = hashlib.sha256(text.encode()).hexdigest()
    existing = await db.scalar(
        select(KbDocument).where(KbDocument.tenant_id == tenant_id, KbDocument.source_uri == source_uri)
    )
    if existing and existing.checksum == checksum and existing.embedding_model == embedder.model_id:
        return existing
    if existing:
        await db.execute(delete(KbDocument).where(KbDocument.id == existing.id))  # cascades to its chunks

    chunks = chunk_document(title, text)
    vectors: list[list[float]] = []
    for i in range(0, len(chunks), EMBED_BATCH):
        vectors += await embedder.embed([c.content for c in chunks[i:i + EMBED_BATCH]])

    doc = KbDocument(
        tenant_id=tenant_id, title=title, source_type=source_type, source_uri=source_uri,
        checksum=checksum, embedding_model=embedder.model_id, chunk_count=len(chunks),
    )
    db.add(doc)
    await db.flush()
    db.add_all(
        KbChunk(tenant_id=tenant_id, document_id=doc.id, chunk_index=i, heading=c.heading, content=c.content, embedding=v)
        for i, (c, v) in enumerate(zip(chunks, vectors))
    )
    log.info("rag.ingested", extra={"data": {"title": title, "chunks": len(chunks), "model": embedder.model_id}})
    return doc


async def ingest_source(db: AsyncSession, tenant_id: uuid.UUID, source: str, embedder: Embedder) -> KbDocument:
    title, source_type, text = load_source(source)
    return await ingest_text(db, tenant_id, title=title, source_type=source_type, source_uri=source, text=text, embedder=embedder)


async def _main(tenant_slug: str, sources: list[str]) -> None:
    from app.core.db import SessionLocal

    async with SessionLocal() as db:
        tenant = await db.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
        if tenant is None:
            raise SystemExit(f"Unknown tenant '{tenant_slug}'")
        for source in sources:
            doc = await ingest_source(db, tenant.id, source, get_embedder())
            print(f"ingested {doc.title!r}: {doc.chunk_count} chunks")
        await db.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest documents into a tenant's knowledge base")
    parser.add_argument("--tenant", default="cloudbooks")
    parser.add_argument("sources", nargs="+", help="file paths (globs ok), or URLs")
    args = parser.parse_args()
    expanded = [p for s in args.sources for p in (glob.glob(s) if not s.startswith("http") else [s])]
    asyncio.run(_main(args.tenant, expanded))
