# VoxSell Architecture

VoxSell is an AI SDR: it calls or answers leads, qualifies them (BANT), answers from a
knowledge base (RAG), books demos, and writes everything to a built-in CRM.

**Core design rule:** the agent brain (`AgentSession`: `greet()`, `handle_user_turn(text)`,
`end()`) is transport-agnostic. The text simulator, the browser MVP and the production
voice worker all drive the same three methods, so swapping the audio layer never touches
the agent logic.

## (a) System architecture: MVP (this repo)

```mermaid
flowchart LR
  subgraph Browser
    CALL["call.html<br/>Web Speech API STT (en-IN / hi-IN)<br/>speechSynthesis TTS + barge-in"]
    CRM["crm.html<br/>leads, transcripts, stats<br/>polls every 5 s"]
  end
  subgraph API["FastAPI (stateless except live sessions)"]
    CA["/api/calls<br/>start · turn · end"]
    CR["/api/leads · /api/stats"]
    S["AgentSession<br/>stage machine · guardrails"]
    T["Tool registry<br/>search_kb · check_availability · book_demo<br/>update_qualification · log_objection<br/>create_follow_up_task · end_call"]
    PC["Post-call analysis<br/>(BackgroundTask)"]
  end
  LLM["FallbackLLM<br/>Groq gpt-oss-120b → gpt-oss-20b"]
  EMB["fastembed (local ONNX)<br/>multilingual MiniLM, ~12 ms/query"]
  PG[("PostgreSQL 16 + pgvector<br/>CRM · calls · KB chunks")]
  R[("Redis")]

  CALL -- text --> CA --> S --> T
  S <--> LLM
  T --> EMB
  T --> PG
  S --> PG
  CA -- on end --> PC --> LLM
  PC --> PG
  CRM --> CR --> PG
  API -.health.-> R
```

## (a2) Target production architecture

```mermaid
flowchart LR
  PHONE["PSTN caller"] --> SIP["Twilio / Exotel SIP trunk"] --> SFU
  WEB["Browser WebRTC"] --> SFU["LiveKit SFU (cloud or self-hosted)"]
  SFU <--> VW["Voice worker pool (LiveKit Agents)<br/>Silero VAD · turn detection · barge-in<br/>AgentSession (same code)"]
  VW <--> STT["Deepgram streaming STT<br/>(multilingual)"]
  VW <--> TTS["Cartesia TTS<br/>ElevenLabs fallback"]
  VW <--> LLMP["LLM gateway: FallbackLLM<br/>Groq → second provider"]
  VW --> Q[("Redis: queue + pub/sub")]
  Q --> W["arq workers<br/>post-call · CRM sync · emails"]
  API["FastAPI pods (stateless, autoscaled)"] --> PGP[("Postgres primary")]
  PGP --> PGR[("read replicas")]
  W --> PGP
  VW --> PGP
  API --> VDB[("vector DB when > ~10M chunks<br/>(pgvector until then)")]
  DASH["Next.js CRM dashboard"] --> API
  Q -- live updates --> API -- SSE/WebSocket --> DASH
  W --> HS["CRM adapters: HubSpot / Salesforce"]
```

What changes from MVP to production: the browser's Web Speech API is replaced by LiveKit +
Deepgram + Cartesia; BackgroundTasks by an arq queue; polling by SSE; the single demo tenant
by JWT-scoped tenants with Postgres row-level security. `AgentSession` stays the same.

## (b) Real-time call sequence (one turn)

```mermaid
sequenceDiagram
  participant L as Lead (browser / phone)
  participant V as Audio layer (Web Speech MVP / LiveKit worker)
  participant S as AgentSession
  participant M as LLM (FallbackLLM)
  participant K as Tools + KB (Postgres/pgvector)

  V->>S: start(lead) loads long-term memory (profile, notes, past summaries)
  S-->>V: templated greeting (0 ms model latency)
  L->>V: speech
  V->>S: handle_user_turn(text) [STT final]
  S->>S: detect language (en / hi / Hinglish, ~0 ms)
  S->>M: system prompt (stage goal, BANT so far, language) + history + tool schemas
  M-->>S: tool call, e.g. search_knowledge_base("Growth plan price")
  S->>K: hybrid search (vector + full-text, RRF, tenant-scoped)
  K-->>S: top-3 chunks + relevance gate (found / missing_terms)
  S->>M: tool result
  M-->>S: streamed reply (TTFT measured)
  S->>S: price guardrail · promise safety net
  S-->>V: reply text + latency
  V-->>L: TTS audio (barge-in cancels it if the lead speaks)
```

Measured on Groq free tier (see README): LLM time-to-first-token 390–770 ms; first word
after a tool round ~1.5 s end-to-end. Phase-2 production adds a filler line ("Let me
check that…") spoken immediately when a turn starts with a tool call.

## (c) Post-call pipeline

```mermaid
flowchart TD
  E["POST /api/calls/{id}/end"] --> C["Call marked completed<br/>(BANT, objections, tokens, models used)"]
  C --> J["Background job: analyze_call"]
  J --> P["Load transcript + lead + appointment"]
  P --> LL["1 LLM call → JSON<br/>summary · sentiment + trend · fit score<br/>objections · buying signals · next action · email draft"]
  LL --> V{"Pydantic valid?"}
  V -- no --> RT["retry once"] --> V2{"valid?"}
  V2 -- no --> FB["deterministic fallback"]
  V -- yes --> SC
  V2 -- yes --> SC
  FB --> SC["Hybrid score = 0.7 × BANT rules + 0.3 × LLM fit"]
  SC --> W["Write call (status analyzed) + lead (score, sentiment, next action)<br/>+ Note (summary = long-term memory for the next call)"]
  W --> D["CRM dashboard shows it on next refresh"]
```

## (d) Data model (ERD)

Every business table carries `tenant_id` (a test fails if a new table doesn't).

```mermaid
erDiagram
  TENANTS ||--o{ USERS : has
  TENANTS ||--o{ LEADS : owns
  LEADS ||--o{ CONTACTS : "stakeholders"
  LEADS ||--o{ DEALS : "opportunities"
  LEADS ||--o{ CALLS : receives
  LEADS ||--o{ NOTES : "long-term memory"
  LEADS ||--o{ TASKS : "follow-ups"
  LEADS ||--o{ APPOINTMENTS : books
  CALLS ||--o{ CALL_TURNS : "transcript + latency"
  AVAILABILITY_SLOTS ||--o| APPOINTMENTS : "one active per slot"
  TENANTS ||--o{ KB_DOCUMENTS : owns
  KB_DOCUMENTS ||--o{ KB_CHUNKS : "chunked"

  LEADS { uuid id string stage string language jsonb bant int bant_score float sentiment bool consent_to_call }
  CALLS { uuid id string channel string status text summary float sentiment_score jsonb objections text follow_up_email jsonb metrics }
  CALL_TURNS { int seq string role text text jsonb latency jsonb citations bool interrupted }
  APPOINTMENTS { uuid slot_id string status string meeting_url }
  KB_CHUNKS { text content vector embedding_1536 tsvector search_vector string heading }
```

Notable constraints: `uq_appointments_active_slot` (partial unique index: one non-cancelled
appointment per slot) is the database-level double-booking guard behind the `SELECT … FOR UPDATE`
lock; `kb_chunks.search_vector` is a generated, heading-weighted tsvector (migration 0003).
