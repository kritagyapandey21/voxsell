# Scaling VoxSell to 1,00,000 users

## Assumptions (stated so they can be challenged)

| Assumption | Value | Why |
|---|---|---|
| "User" | an end-lead engaged by a tenant's AI SDR in a month | the unit that drives cost and load |
| Users | 1,00,000 / month across all tenants (~1,000 tenants × 100) | |
| Calls per user | 2 (first call + follow-up) | |
| Call length | 3 min, ~6 agent turns | matches our simulated calls |
| Call minutes | **6,00,000 / month** | 1L × 2 × 3 |
| Calling window | 10 h/day × 22 days = 13,200 min | business hours, India |
| Average concurrency | 600,000 / 13,200 ≈ **45 calls** | |
| Peak concurrency | 4× average ≈ **180 concurrent calls** | morning spikes, campaign launches |
| LLM tokens per turn | ~2,200 prompt + ~70 completion | measured: 10–16K prompt tokens per 6-turn call |

Derived peak load: 180 calls × 1 turn / 10 s ≈ **18 turns/s** → ~40K prompt tokens/s ≈
**2.4M tokens/min**. The free Groq tier we test on allows 8K tokens/min per model, so
**LLM throughput is the first real bottleneck**, not the API or database.

## Component by component

**Stateless API (FastAPI).** No per-request state except live MVP sessions; in production
live call state lives in the voice worker. Run behind a load balancer, autoscale on CPU/RPS
(Kubernetes HPA or Render/Fly autoscaling). 18 turns/s plus dashboard traffic is a handful
of pods.

**Voice worker pool (LiveKit Agents), sized by concurrent calls, not RPS.** Each worker runs
VAD, turn detection and audio routing; STT/TTS/LLM are remote. Plan ~20–25 concurrent calls
per 4 vCPU worker → **8–10 workers at peak + 30% headroom**, autoscaled on active-session
count. Calls are pinned to one worker for their lifetime (LiveKit dispatch), so in-memory
conversation state is fine; snapshot to Redis for crash recovery.

**LiveKit SFU.** LiveKit Cloud scales transparently; self-hosted LiveKit scales horizontally
with Redis for node coordination. 180 audio-only rooms is small for an SFU.

**Queue-based post-call processing.** Today: FastAPI BackgroundTask. At scale: Redis + arq
workers (or Celery/SQS), so analysis bursts never steal CPU from live calls; retries with
backoff; idempotent jobs keyed by call_id. 6L call-min ≈ 2L analyses/month ≈ 0.1 jobs/s average.

**LLM capacity.** Paid tier / dedicated capacity on the primary provider, plus the
`FallbackLLM` chain across providers (already built: retry once, fail over, 60 s cooldown).
Per-tenant token budgets in Redis. Cache repeated FAQ answers (below). Use the smaller model
for post-call analysis (not latency-critical).

**Postgres.**
- `call_turns` is the fastest-growing table: ~6 rows per call-minute → ~3.6M rows/month.
  Partition by month (declarative partitioning); keep 90 days hot, archive to object storage.
- Read replicas serve the dashboard/analytics; writes (turns, bookings) go to the primary.
- Tenant isolation via `tenant_id` + row-level security; the largest tenants can move to their
  own partition or schema without code changes because every query is already tenant-scoped.
- Connection pooling via PgBouncer (asyncpg: session mode or `statement_cache_size=0`).

**pgvector → dedicated vector DB.** Demo KB = 30 chunks; a typical tenant has 1–5K chunks →
~5M vectors for 1,000 tenants. pgvector HNSW handles this; migrate (Qdrant / Turbopuffer /
pgvectorscale) when total vectors exceed ~10–50M or filtered p95 search > 50 ms. The
`hybrid_search` function is the only code that changes; the eval script
(`dev.ps1 eval`) verifies quality after migration.

**Caching.**
- Query-embedding cache: Redis key = sha256(model + query) → vector (embedding is ~12 ms locally, but
  saves CPU at scale).
- FAQ answer cache per tenant: the same question asked thousands of times ("Growth plan price?")
  → cached search results, invalidated on KB re-ingest (checksum already tracked).
- Prompt caching on providers that support it (system prompt + tool schemas are ~1.1K tokens of
  every call).

**Rate limiting and back-pressure.**
- Per-tenant token-bucket limits on call starts and API requests (Redis).
- Outbound dialer reads from a queue and only dials when a voice-worker slot and LLM budget
  are available; if the queue is too deep, slow campaigns rather than degrade live calls.
- On LLM 429: fail over within 2 s (`LLM_MAX_RATE_LIMIT_WAIT_S`), never leave dead air.

## Load-test plan

1. **API + agent logic:** k6 or Locust hitting `/api/calls/{id}/turn` with `LLM_PROVIDER=mock`
   (removes LLM cost/variance), target 50 turns/s, p95 < 150 ms server time.
2. **Real LLM:** `python simulate_call.py --all --repeat N` in parallel processes against a paid
   tier; measure pass rate, first-word latency p50/p95, failover rate.
3. **Voice:** LiveKit's load tester (`lk load-test`) with synthetic audio participants, ramp to
   200 concurrent rooms; watch worker CPU, STT/TTS latency, barge-in correctness.
4. **SLOs to pass:** p95 time-to-first-word < 1.2 s; post-call analysis < 60 s after hang-up;
   zero double bookings (DB constraint makes this a hard guarantee); error rate < 0.5%.
