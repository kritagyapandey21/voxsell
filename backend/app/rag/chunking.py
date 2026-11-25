"""Split documents into retrieval-sized chunks.

Strategy: split on Markdown headings first (one FAQ answer or one pricing plan
per chunk keeps answers whole), then window long sections with overlap.
Each chunk starts with "Doc title > Section heading" so the embedding and the
keyword index both know the context. A chunk saying "₹2,999 per month" is
useless if it doesn't also say which plan.
"""
import re
from dataclasses import dataclass

MAX_CHARS = 1200
OVERLAP_CHARS = 150
HEADING = re.compile(r"^#{1,6}\s+(.*)$")


@dataclass
class Chunk:
    heading: str | None
    content: str


def _sections(text: str) -> list[tuple[str | None, str]]:
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in text.splitlines():
        if match := HEADING.match(line.strip()):
            sections.append((match.group(1).strip(), []))
        else:
            sections[-1][1].append(line)
    return [(heading, "\n".join(lines).strip()) for heading, lines in sections if heading or "".join(lines).strip()]


def _windows(body: str) -> list[str]:
    """Split a long body at paragraph boundaries into ~MAX_CHARS windows with overlap."""
    if len(body) <= MAX_CHARS:
        return [body]
    windows, current = [], ""
    for paragraph in re.split(r"\n\s*\n", body):
        if current and len(current) + len(paragraph) > MAX_CHARS:
            windows.append(current.strip())
            current = current[-OVERLAP_CHARS:]  # carry context into the next window
        current += "\n\n" + paragraph
    windows.append(current.strip())
    # A single huge paragraph can still exceed the limit: hard-split only those.
    step = MAX_CHARS - OVERLAP_CHARS
    return [piece for w in windows for piece in ([w] if len(w) <= MAX_CHARS else [w[i:i + MAX_CHARS] for i in range(0, len(w), step)])]


def chunk_document(title: str, text: str) -> list[Chunk]:
    chunks = []
    for heading, body in _sections(text):
        label = f"{title} > {heading}" if heading and heading != title else title
        for window in _windows(body):
            chunks.append(Chunk(heading=heading, content=f"{label}\n{window}".strip()))
    return chunks
