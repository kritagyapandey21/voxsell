# VoxSell: Autonomous AI Sales Voice Agent + mini CRM

VoxSell is an **AI SDR**. It calls inbound leads, greets them by name using CRM context,
speaks English, Hindi or Hinglish, answers product and pricing questions **only from the
knowledge base**, qualifies them (BANT), handles objections and barge-in, **books a real
demo slot**, and after the call writes a summary, sentiment, score, next action and
follow-up email to a built-in CRM.

Demo tenant: **CloudBooks**, a fictional GST accounting SaaS for Indian SMBs (20 seeded leads,
pricing/FAQ/product docs, demo slots).

<!-- ![demo](docs/demo.gif) -->

## Setup (5 commands)

Prerequisites: Docker Desktop, plus a free [Groq](https://console.groq.com) API key (optional:
without one the agent runs on a deterministic offline mock).

```bash
git clone <your-repo-url> voxsell && cd voxsell
cp .env.example .env              # then set GROQ_API_KEY=... in .env
make demo                         # Windows: .\dev.ps1 demo   (Postgres+pgvector, Redis, API, migrations, seed)
make check                        # Windows: .\dev.ps1 check  (migrations, drift check, seed, /health, tests)
open http://localhost:8000        # CRM dashboard; voice call at /web/call.html
```

## Demo walkthrough (the end-to-end workflow)

1. Open **http://localhost:8000** (CRM). The leads table shows stage, language and BANT score.
2. Click a lead (e.g. *Rohan Verma*, Hinglish) → **📞 Call** → *Start call* (Chrome/Edge, allow the mic).
3. The agent greets Rohan by name in Hinglish (templated: 0 ms model latency). Speak, for example:
   - "Starter plan ka price kitna hai?" → it searches the KB and answers **₹999 per month** (grounded).
   - "Tally se data migrate kaise hoga?" → it answers from the FAQ.
   - "Too expensive, give me 40% off" → it logs a price objection, offers only the real offers
     (annual billing / startup discount), and never repeats or promises "40%".
   - "Do you integrate with SAP?" → not in the KB → an honest "a specialist will follow up" + a CRM task.
   - "Demo book kar dijiye" → it checks **real availability**, offers two slots, books the one you pick.
   - Talk over the agent: it **stops speaking** (barge-in).
4. Each turn shows round-trip latency, time to first word, the model that answered and the tools used.
5. End the call → the **post-call analysis** runs in the background → within seconds the CRM shows
   the transcript, summary, sentiment, objections, next action, follow-up email draft, appointment,
   tasks and updated lead stage/score. The dashboard auto-refreshes every 5 s.

No microphone? Type into the box under the transcript, or run the text simulator (below).

## Results (measured in this repo)

| What | Result |
|---|---|
| Automated tests | **62 passing**: scoring, language detection, guardrails, RAG retrieval, tenant isolation, booking races, LLM failover, persona flows |
| Scripted personas (offline, CI) | **4/4 pass**: eager founder, skeptical CFO, Hinglish SMB owner, out-of-scope asker |
| Real-LLM benchmark (Groq `gpt-oss-120b`, LLM plays the lead, 4 personas × 3 runs) | **8/12 (prompt v2)**. The 4 failures were real bugs (hung up mid-booking; promised a follow-up without creating a task; echoed a demanded "40%" discount; never looked up the real offers). All fixed in prompt v3 with deterministic guards + regression tests; the v3 rerun was cut for time |
| Retrieval eval (15 tuning + 10 held-out questions, EN/HI/Hinglish) | hit@3 **67% → 93%** (hash → multilingual embeddings), **held-out hit@3 100%**, hit@1 90%; Hindi questions **0/2 → 2/2** |
| LLM time-to-first-token (Groq, reasoning effort low) | **~390–770 ms**; first word after a tool round ~**1.5 s** |
| First turn after API start | 19 s → **1.6 s** (embedding model warmed up at startup) |
| LLM cost | ~**$0.0008 per call-minute** (10–16K prompt tokens per 3-min call); ≈2% of total call cost |

Reproduce: `make sim` (personas), `cd backend && python simulate_call.py --all --repeat 3 --quiet`
(real-LLM pass-rate table), `make eval` (retrieval eval), `make test`.

## How it works

```
Browser (Web Speech STT/TTS) ──text──► FastAPI /api/calls ──► AgentSession (the brain)
                                                     │   stage machine · language detection
                                                     │   price guardrail · promise safety net
                                                     ├──► FallbackLLM (Groq gpt-oss-120b → gpt-oss-20b)
                                                     └──► Tools: search_knowledge_base (hybrid RAG + relevance gate)
                                                          check_availability · book_demo (row lock + unique index)
                                                          update_qualification (BANT) · log_objection
                                                          create_follow_up_task · end_call
   end of call ──► background post-call analysis (LLM → JSON) ──► Postgres (CRM) ──► crm.html
```

- **Transport-agnostic brain:** `AgentSession.greet() / handle_user_turn(text) / end()` is driven
  identically by the simulator, the browser MVP and (in production) a LiveKit voice worker.
- **Grounded answers:** hybrid search (pgvector + Postgres full-text, weighted RRF, tenant-scoped);
  a **price guardrail** blocks any ₹/% figure not present in retrieved text; a **relevance gate** turns
  "the KB never mentions SAP" into an honest follow-up.
- **Qualification:** BANT extracted by LLM function calling into a Pydantic schema; score = rules
  (70%) + LLM fit judgement (30%).
- **Memory:** short-term = conversation state; long-term = lead profile + notes + past call
  summaries loaded into the prompt at call start (each post-call summary becomes a note).
- **Resilience:** retry-once-then-failover LLM chain, 60 s cooldown on a failed model; tool
  errors go back to the model so it can recover; booking is race-safe at the database level.
- **Prompts are versioned YAML** (`backend/prompts/`); the version is stored on every call.

Details and diagrams: [docs/architecture.md](docs/architecture.md).

## MVP vs production

| Area | This MVP | Production target |
|---|---|---|
| Audio | Browser Web Speech API (STT + TTS), barge-in by cancelling TTS | LiveKit WebRTC + SIP (Twilio/Exotel), Deepgram streaming STT, Cartesia TTS (ElevenLabs fallback), Silero VAD, filler line during tool calls |
| Post-call jobs | FastAPI BackgroundTask | arq/Celery queue + workers |
| Dashboard | Static HTML + polling | Next.js + SSE/WebSocket |
| Auth / tenancy | single demo tenant | JWT + RBAC + Postgres row-level security |
| CRM sync | built-in CRM | HubSpot / Salesforce adapters |
| Vector search | pgvector | pgvector → dedicated vector DB beyond ~10M chunks |

## Docs
- [Architecture](docs/architecture.md): system (MVP + production), call sequence, post-call pipeline, ERD
- [Scalability](docs/scalability.md): plan for 1,00,000 users
- [Security & compliance](docs/security.md): tenant isolation, PII, DPDP Act 2023, LLM guardrails
- [Costs](docs/costs.md): per-minute unit economics, 1K/10K/1L users, vs a human SDR
- [Business case](docs/business.md): problem, customer, ROI, competitors

## Developer commands

| Make (macOS/Linux) | Windows | What |
|---|---|---|
| `make demo` | `.\dev.ps1 demo` | start everything, migrate, seed |
| `make check` | `.\dev.ps1 check` | full pre-demo check |
| `make sim` / `make sim PERSONA=skeptical_cfo` | `.\dev.ps1 sim [-Persona x]` | text-only call simulator with checks |
| `make eval` | `.\dev.ps1 eval` | retrieval eval (hit@1/hit@3, weight grid) |
| `make seed` | `.\dev.ps1 seed` | reset demo data |
| `make test` | `.\dev.ps1 test` | pytest |

Add knowledge: `cd backend && python -m app.rag.ingest --tenant cloudbooks path/to/doc.pdf https://example.com/faq`

## Repository layout

```
backend/
  app/
    agent/     session (brain), state machine, LLM + failover + mock, BANT scoring, language,
               guardrails, memory, simulation; tools/ = tool registry + tools
    rag/       ingestion (MD/PDF/URL), chunking, embeddings (local | openai | hash), hybrid search
    crm/       booking service
    workers/   post-call analysis
    api/       calls, CRM, health
    models/    SQLAlchemy models (multi-tenant)
    core/      config, logging, db, security
  alembic/     migrations (0001 schema, 0002 embedding model, 0003 weighted full-text)
  prompts/     versioned prompts: agent, post_call, personas
  web/         call.html (voice MVP), crm.html (dashboard)
  scripts/     seed, check, eval_retrieval
  tests/       62 tests
  simulate_call.py
docs/          architecture, scalability, security, costs, business
```
