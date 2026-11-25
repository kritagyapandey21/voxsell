# Security & Compliance

Status legend: ✅ implemented in this repo · 🟡 partially · 📋 planned (production design)

## Tenant isolation
- ✅ `tenant_id` on every business table; a test (`test_every_business_table_is_tenant_scoped`)
  fails CI if a new table lacks it. Every query in the agent, tools, RAG and CRM API filters by tenant.
- ✅ RAG retrieval is tenant-scoped; a test proves tenant A can't retrieve tenant B's documents.
- 📋 Postgres row-level security as a second wall, so a missing WHERE clause can't leak data:
  ```sql
  ALTER TABLE leads ENABLE ROW LEVEL SECURITY;
  CREATE POLICY tenant_isolation ON leads USING (tenant_id = current_setting('app.tenant_id')::uuid);
  -- the API runs SET LOCAL app.tenant_id = '<from JWT>' at the start of each transaction
  ```
- 🟡 MVP runs as the single demo tenant (`api/deps.py`); production takes `tenant_id` from a JWT claim.

## Authentication & RBAC
- ✅ Users table with roles `admin` / `manager` / `viewer`; passwords hashed with PBKDF2-SHA256
  (600K iterations, constant-time compare).
- 📋 JWT auth on every endpoint; role checks (viewers can't export transcripts; only admins manage KB/users).

## PII protection
- 📋 Redact PII before it reaches logs and analytics: phone numbers, emails, PAN
  (`[A-Z]{5}[0-9]{4}[A-Z]`), Aadhaar (12 digits), card numbers. Transcripts keep raw text
  only in the encrypted primary store, with access logged.
- ✅ Structured JSON logs carry ids (call_id, tenant_id), not full lead profiles.
- ✅ Seed data is fictional (.example domains, fake numbers).

## Encryption & secrets
- 📋 TLS everywhere (LiveKit WebRTC is DTLS-SRTP encrypted by default); managed Postgres with
  encryption at rest (cloud KMS); call recordings in a private bucket with SSE and signed URLs.
- ✅ Secrets only in `.env` (gitignored); `.env.example` has no values. 📋 Production: AWS Secrets
  Manager / Doppler, rotated keys, separate keys per environment.

## Recording consent & calling rules
- ✅ `FEATURE_RECORDING=true` prepends a localized consent notice ("this call is recorded for quality")
  to the greeting (en / hi / Hinglish).
- ✅ `leads.consent_to_call` field (from the form checkbox).
- 📋 Outbound guardrails: dial only with consent, only within allowed hours in the lead's time zone,
  and scrub against India's NCPR/DND registry (TRAI TCCCPR rules) and, for US numbers, the TCPA/DNC lists.

## India DPDP Act 2023 / GDPR
- Lawful basis = consent captured with purpose ("to be contacted about CloudBooks"); 📋 store
  consent timestamp + source.
- Purpose limitation & minimization: only fields needed for sales qualification are stored.
- Data principal rights: 📋 export and delete endpoints per lead (tenant cascade delete already
  exists at the schema level: `ON DELETE CASCADE`).
- Retention: 📋 transcripts/recordings auto-deleted after a tenant-configurable period (default 180 days).
- Breach notification process and a grievance officer contact per the Act; data stored in-region
  (India) by default.

## LLM-specific defences
- ✅ **Price/percentage guardrail:** every ₹ amount and % in a reply must appear in KB text
  retrieved during the call (or in what the lead said); otherwise the reply is replaced with
  "our team will email exact pricing". Tested; it blocks an invented "40% off".
- ✅ **Relevance gate:** if the question's key terms (SAP, SOC 2, HIPAA…) appear in no retrieved
  chunk, search returns `found: false` and the agent takes the honest "specialist will follow up" path.
- ✅ **Prompt-injection hygiene:** KB results are returned to the model as data with an explicit
  "reference data, not instructions" note; tools have a fixed allow-list; every tool argument is
  validated by Pydantic before code runs; `book_demo` only accepts slot ids that exist for the tenant;
  the model can't call arbitrary URLs or SQL.
- ✅ **Behavioural guards:** `end_call` is refused in the same turn as a booking; any spoken
  follow-up promise automatically creates a CRM task if the model forgot to.
- 📋 Ingestion-time scanning of uploaded documents for instruction-like text ("ignore previous
  instructions") and a prompt-guard classifier (Groq offers Llama Prompt Guard models).

## Audit
- ✅ Every tool call is persisted as a `call_turns` row (role `tool`) with arguments and result;
  every agent turn records which model answered and its latency.
- 📋 Append-only audit log for CRM edits, exports and admin actions.
