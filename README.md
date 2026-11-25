# VoxSell: Autonomous AI Sales Voice Agent + mini CRM

VoxSell is an AI SDR. It calls or answers inbound leads 24/7, qualifies them (BANT), answers product
questions from a knowledge base (RAG), books demos, and logs everything to a built-in CRM.
The demo tenant is **CloudBooks**, a fictional GST accounting SaaS for Indian SMBs.

> Status: **Phase 0 done** (scaffold, data model, migrations, seed). The README grows with each phase.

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
    agent/     (Phase 1) state machine, prompts loader, tool registry, LLM providers
    rag/       embeddings (openai | local | hash); Phase 1 adds ingestion, chunking, hybrid search
    crm/       (Phase 1/4) CRM services + adapter interface (HubSpot stub)
    voice/     (Phase 2) LiveKit voice worker
    workers/   (Phase 3) arq post-call jobs
    analytics/ (Phase 4) dashboard queries
  alembic/     migrations
  prompts/     (Phase 1) versioned YAML prompts
  data/kb/     knowledge-base source docs per tenant
  scripts/     seed, check (end-to-end smoke check)
  tests/
frontend/      (Phase 4) Next.js CRM dashboard
docs/          (Phase 6) architecture, scalability, security, costs, business, playbook
```
