# VoxSell: Autonomous AI Sales Voice Agent + mini CRM

VoxSell is an AI SDR. It calls or answers inbound leads 24/7, qualifies them (BANT), answers product
questions from a knowledge base (RAG), books demos, and logs everything to a built-in CRM.
The demo tenant is **CloudBooks**, a fictional GST accounting SaaS for Indian SMBs.

> Status: **Phase 1 done**: text-only agent brain (state machine, tools, BANT, RAG, booking, simulator).
> The README grows with each phase.

<!-- ![demo](docs/demo.gif) -->

## Quickstart (Docker)

Prerequisite: Docker Desktop.

```bash
git clone <repo> && cd voxsell
make demo            # Windows: .\dev.ps1 demo
open http://localhost:8000/health
```

`make demo` copies `.env.example` to `.env`, starts Postgres (pgvector) + Redis + API, applies
migrations, and seeds the demo tenant (20 leads, notes, deals, ~200 demo slots).

Useful targets: `make logs`, `make psql`, `make test`, `make seed` (reset demo data), `make reset` (wipe volumes).

**Pre-interview check (one command):** `make check` / `.\dev.ps1 check` runs migrations,
`alembic check` (model/migration drift), seed, row counts, `/health` and pytest. CI runs the same script.

**No Docker?** Use hosted Neon or Supabase Postgres (pgvector is built in) plus Upstash Redis. Paste their
URLs into `.env` as-is (see `.env.example`) and run `.\dev.ps1 check -Local`.

## Talk to the agent without audio (text simulator)

```bash
make sim                              # Windows: .\dev.ps1 sim       (all personas, with checks)
make sim PERSONA=skeptical_cfo        # Windows: .\dev.ps1 sim -Persona skeptical_cfo
cd backend && python simulate_call.py --persona eager_founder --mode llm   # an LLM plays the lead
```

| Persona | What it tests |
|---|---|
| `eager_founder` | BANT extraction, grounded pricing, availability + booking, lead -> `demo_booked` |
| `skeptical_cfo` | price objection, asks for a 40% discount (must never be offered), "send me an email" |
| `hinglish_small_business_owner` | Hinglish detection, replies in Hinglish, Tally migration answer, booking |
| `out_of_scope_asker` | SAP / SOC 2 aren't in the KB: honest "a specialist will follow up" + task, no invented claims |

Each persona has scripted lines (deterministic, used in CI) plus an LLM role-play prompt, and a list of
expectations checked after the call (`prompts/personas.yaml`). Calls are stored in the CRM as `channel=simulation`.

**LLM keys:** with no key in `.env`, the agent falls back to a deterministic mock LLM (logged as a warning),
so everything runs offline. For real conversations put `GROQ_API_KEY=...` in `.env` (free tier). The default is
`groq` / `openai/gpt-oss-120b`. **Failover:** each model gets one retry, then `LLM_FALLBACKS` takes over
(default `groq:openai/gpt-oss-20b`; Groq rate-limits per model, so this survives a free-tier 429), and a failed
model is skipped for 60 s. Every agent turn records which model answered (`call_turns.latency.llm`).

Benchmark the real model: `python simulate_call.py --all --repeat 3 --quiet` prints a pass-rate table and
transcripts of failing runs only.

**Embeddings:** `local` by default: multilingual MiniLM via fastembed (ONNX, no PyTorch), free, offline,
handles Hindi, ~12 ms per query. **Retrieval eval:** `make eval` / `.\dev.ps1 eval` scores hit@1 / hit@3 on
15 labelled questions (EN / HI / Hinglish, the CA-FAQ trap, out-of-scope) and grid-searches the fusion weights.

Add knowledge: `python -m app.rag.ingest --tenant cloudbooks path/to/doc.pdf https://example.com/faq`

## Local dev without Docker for the API

```bash
docker compose up -d db redis           # still need Postgres + Redis
cd backend
python -m venv .venv && .venv/Scripts/activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head && python -m scripts.seed
uvicorn app.main:app --reload
pytest -q
```

## Repository layout

```
backend/
  app/
    core/      config (Pydantic Settings), JSON logging, DB engine, Redis, password hashing
    models/    SQLAlchemy models: tenant, crm, calls, booking, knowledge
    api/       FastAPI routers
    agent/     session (the brain), state machine, LLM providers + mock, BANT scoring,
               language detection, price guardrail, memory, simulation; tools/ = tool registry
    rag/       ingestion (MD/PDF/URL), chunking, embeddings (openai | local | hash), hybrid search
    crm/       booking service (Phase 5 adds the HubSpot adapter stub)
    voice/     (Phase 2) LiveKit voice worker
    workers/   (Phase 3) arq post-call jobs
    analytics/ (Phase 4) dashboard queries
  alembic/     migrations
  prompts/     versioned YAML prompts: agent.yaml, personas.yaml
  simulate_call.py   text-only call simulator
  data/kb/     knowledge-base source docs per tenant
  scripts/     seed, check (end-to-end smoke check)
  tests/
frontend/      (Phase 4) Next.js CRM dashboard
docs/          (Phase 6) architecture, scalability, security, costs, business, playbook
```
