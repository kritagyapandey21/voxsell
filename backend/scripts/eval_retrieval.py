"""Retrieval eval: does the right KB chunk land in the top 3?  `python -m scripts.eval_retrieval`

Questions in English, Hinglish and Hindi, each labelled with the chunk(s) that
answer it. Two sets:
  * TUNING (15): the weight grid search runs on these. The tuning set includes:
  * the CA-FAQ trap: plan-price questions must not retrieve the CA program FAQ,
  * out-of-scope questions (SAP, SOC 2): the expected chunk is the evidence that lets
    the agent say "no / not listed" honestly (the integrations list, the security FAQ).
  * HELD_OUT (10): different phrasings and chunks, never used for tuning. They're scored
    only with the chosen defaults, which tells us whether the tuning generalises or overfits.

For each embedder it builds a throwaway tenant, ingests the KB, scores hit@1 / hit@3
with the current defaults, then grid-searches the keyword weight and heading boost.
Exit code 1 if the current defaults miss the target hit@3 with the active embedder.
"""
import asyncio
import sys
import uuid
from itertools import product
from pathlib import Path

from sqlalchemy import delete

from app.core.db import SessionLocal, engine
from app.models import Tenant
from app.rag.embeddings import DEFAULT_MODELS, HashEmbedder, LocalEmbedder, get_embedder
from app.rag.ingest import ingest_text, load_source
from app.rag.search import HEADING_WEIGHT, KEYWORD_WEIGHT, hybrid_search

KB_DIR = Path(__file__).resolve().parents[1] / "data" / "kb" / "cloudbooks"
TARGET_HIT_AT_3 = 0.9
TARGET_HELD_OUT_HIT_AT_3 = 0.8

# (question, language, headings that count as a correct hit: substring match on the chunk source)
TUNING = [
    ("How much is the Growth plan per month?", "en", ["Growth plan"]),
    ("What does the Business plan cost?", "en", ["Business plan:"]),  # CA-FAQ trap
    ("Do you have a plan for chartered accountants?", "en", ["chartered accountants"]),
    ("Can I move my existing data from Tally?", "en", ["from Tally"]),
    ("Is there any discount for startups?", "en", ["Discounts and offers"]),
    ("Can I bill my US customers in dollars?", "en", ["multi-currency", "Business plan:"]),
    ("Does it work without internet?", "en", ["offline"]),
    ("Does CloudBooks integrate with SAP?", "en", ["integrations"]),  # out of scope: list shows no SAP
    ("Do you have a SOC 2 Type II report?", "en", ["secure"]),  # out of scope: ISO 27001 only
    ("Starter plan ka price kitna hai?", "hinglish", ["Starter plan"]),
    ("Tally se data migrate kaise hoga?", "hinglish", ["from Tally"]),
    ("Payroll ke liye extra charge kitna hai?", "hinglish", ["Add-ons"]),
    ("Free trial milta hai kya?", "hinglish", ["try it before buying", "CloudBooks Pricing\n"]),
    ("ग्रोथ प्लान की कीमत क्या है?", "hi", ["Growth plan"]),
    ("क्या मेरा डेटा सुरक्षित है?", "hi", ["secure"]),
]
HELD_OUT = [
    ("What's included in the Starter plan?", "en", ["Starter plan"]),
    ("Can I connect my HDFC bank account?", "en", ["Bank reconciliation"]),
    ("Do you support e-way bills?", "en", ["GST compliant", "Growth plan"]),
    ("How many users does the Business plan allow?", "en", ["Business plan:"]),
    ("Is there an API for building custom integrations?", "en", ["integrations", "Business plan:"]),
    ("How long does it take to get started?", "en", ["onboarding"]),
    ("Annual payment pe kitna discount milega?", "hinglish", ["Annual billing discount"]),
    ("Cancel karun toh refund milega?", "hinglish", ["Refunds and cancellation"]),
    ("Kya aapke paas Shopify integration hai?", "hinglish", ["integrations"]),
    ("क्या मोबाइल ऐप है?", "hi", ["mobile app"]),
]
KEYWORD_WEIGHTS = [0.6, 0.8, 1.0, 1.2, 1.5, 2.0]
HEADING_WEIGHTS = [0.1, 0.4, 1.0]  # 0.1 = no heading boost


def _is_hit(hit, expected: list[str]) -> bool:
    text = hit.content.split("\n", 1)[0] + "\n"
    return any(e.lower() in text.lower() for e in expected)


async def score(tenant_id, embedder, keyword_weight: float, heading_weight: float, questions=TUNING) -> tuple[float, float, list[str]]:
    hit1 = hit3 = 0
    misses = []
    async with SessionLocal() as db:
        for question, lang, expected in questions:
            hits = await hybrid_search(db, tenant_id, question, embedder, k=3,
                                       keyword_weight=keyword_weight, heading_weight=heading_weight)
            hit1 += bool(hits) and _is_hit(hits[0], expected)
            found = any(_is_hit(h, expected) for h in hits)
            hit3 += found
            if not found:
                misses.append(f"[{lang}] {question} -> {[h.source.split(' > ')[-1][:32] for h in hits]}")
    n = len(questions)
    return hit1 / n, hit3 / n, misses


async def evaluate(embedder) -> tuple[float, float]:
    """Returns (tuning hit@3, held-out hit@3) at the current defaults."""
    async with SessionLocal() as db:
        tenant = Tenant(name="Eval", slug=f"eval-{uuid.uuid4().hex[:8]}")
        db.add(tenant)
        await db.flush()
        for path in sorted(KB_DIR.glob("*.md")):
            title, source_type, text = load_source(str(path))
            await ingest_text(db, tenant.id, title=title, source_type=source_type, source_uri=path.name, text=text, embedder=embedder)
        await db.commit()
    try:
        print(f"\n=== Embedder: {embedder.model_id} ===")
        h1, h3, misses = await score(tenant.id, embedder, KEYWORD_WEIGHT, HEADING_WEIGHT)
        print(f"TUNING   ({len(TUNING)} q) at defaults (keyword={KEYWORD_WEIGHT}, heading={HEADING_WEIGHT}): hit@1={h1:.0%}  hit@3={h3:.0%}")
        for miss in misses:
            print(f"   MISS {miss}")
        o1, o3, held_misses = await score(tenant.id, embedder, KEYWORD_WEIGHT, HEADING_WEIGHT, questions=HELD_OUT)
        print(f"HELD-OUT ({len(HELD_OUT)} q, never tuned on):                    hit@1={o1:.0%}  hit@3={o3:.0%}")
        for miss in held_misses:
            print(f"   MISS {miss}")
        print("Grid on TUNING only (hit@3 / hit@1):  rows = keyword weight, columns = heading weight")
        print("        " + "".join(f"h={hw:<11}" for hw in HEADING_WEIGHTS))
        results = {}
        for kw in KEYWORD_WEIGHTS:
            cells = []
            for hw in HEADING_WEIGHTS:
                g1, g3, _ = await score(tenant.id, embedder, kw, hw)
                results[(kw, hw)] = (g3, g1)
                cells.append(f"{g3:.0%} / {g1:.0%}".ljust(13))
            print(f"  k={kw:<4} " + "".join(cells))
        best = max(results, key=lambda key: (results[key], -abs(key[0] - 1.0)))
        print(f"Best: keyword={best[0]}, heading={best[1]} -> hit@3={results[best][0]:.0%}, hit@1={results[best][1]:.0%}")
        return h3, o3
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(Tenant).where(Tenant.id == tenant.id))
            await db.commit()


async def main() -> int:
    active = get_embedder()
    embedders = [HashEmbedder()]
    if active.model_id != HashEmbedder.model_id:
        embedders.append(active)
    elif "--with-local" in sys.argv:
        embedders.append(LocalEmbedder(DEFAULT_MODELS["local"]))
    results = {e.model_id: await evaluate(e) for e in embedders}
    await engine.dispose()
    tuning, held_out = results[embedders[-1].model_id]
    print(f"\nActive embedder {embedders[-1].model_id}: tuning hit@3={tuning:.0%} (target {TARGET_HIT_AT_3:.0%}), "
          f"held-out hit@3={held_out:.0%} (target {TARGET_HELD_OUT_HIT_AT_3:.0%})")
    return 0 if tuning >= TARGET_HIT_AT_3 and held_out >= TARGET_HELD_OUT_HIT_AT_3 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
