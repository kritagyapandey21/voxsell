# Unit Economics & Costs

> **Price sources:** vendor list prices as I understood them in late 2025. They were **not
> re-verified for this submission**, and they change often, so check each vendor's pricing page
> before quoting. Usage numbers (tokens per call, turns, latency) are **measured** in this repo.

## Measured usage (from `simulate_call.py` on Groq)
- A 6-turn simulated call ≈ 3 minutes of conversation
- LLM per call: **10–16K prompt tokens, 300–500 completion tokens, 6–9 LLM calls** (tools add rounds)
- → per call-minute: ~4.5K prompt + ~150 completion tokens
- Embeddings: local fastembed model, **$0**, ~12 ms/query on CPU

## Cost per call-minute (production stack)

| Component | Assumption | Est. $/min |
|---|---|---|
| LLM: Groq `gpt-oss-120b` | ~$0.15 / 1M input, ~$0.75 / 1M output × measured tokens | **0.0008** |
| STT: Deepgram streaming | ~$0.008 / audio min | 0.0080 |
| TTS: Cartesia | agent talks ~50% of the call ≈ 375 chars/min at ~$0.04 / 1K chars | 0.0150 |
| Realtime: LiveKit Cloud | agent session minute | 0.0100 |
| Infra: API, workers, Postgres, Redis, logs | amortised at scale | 0.0030 |
| **Subtotal: browser/WebRTC call** | | **≈ $0.037 / min** |
| Telephony (India outbound via SIP) | ~$0.02–0.04 / min | 0.0300 |
| **Total: phone call** | | **≈ $0.067 / min** |

Per 3-minute call: **~$0.11 (web)**, **~$0.20 (phone)**.
**Insight:** the LLM is only ~2% of the cost. TTS and telephony dominate, so that's where
optimisation effort should go, not model choice.

## Monthly cost by scale
Assumption (same as scalability.md): each user = 2 calls × 3 min = **6 call-min/month**.

| Users / month | Call minutes | Web calls | Phone calls | + fixed infra floor | **Total / month** |
|---|---|---|---|---|---|
| 1,000 | 6,000 | $220 | $400 | ~$100 | **~$320–500** |
| 10,000 | 60,000 | $2,200 | $4,000 | ~$300 | **~$2.5K–4.3K** |
| 1,00,000 | 6,00,000 | $22,000 | $40,000 | ~$1,500 | **~$24K–42K** (before volume discounts) |

At 1L users, negotiated STT/TTS/telephony rates (typically 30–50% off list) bring the total to
roughly **$15K–25K/month**.

## vs a human SDR
| | Human SDR (India) | Human SDR (US) | VoxSell (phone) |
|---|---|---|---|
| Monthly cost | ₹45–60K fully loaded (~$530–700) | ~$6–8K fully loaded | usage-based |
| Connected conversations / month | ~1,100 (50/day) | ~1,100 | unlimited, concurrent |
| Cost per 3-min conversation | ~$0.50–0.65 | ~$5–7 | **~$0.20** |
| Speed to lead | minutes–hours, business hours | same | **seconds, 24/7** |
| Hindi / Hinglish | depends on hire | rare | built in |

Positioning: the AI covers top-of-funnel (instant response, qualification, booking); humans
run the demos and close. ROI comes from conversion (answering in seconds) as much as from cost.

## Suggested pricing tiers
| Tier | Price / month | Included | Overage |
|---|---|---|---|
| Starter | ₹14,999 | 1,500 min, 1 agent, built-in CRM | ₹9/min |
| Growth | ₹49,999 | 6,000 min, phone numbers, HubSpot sync | ₹8/min |
| Scale | custom | volume minutes, SSO, data residency, SLA | negotiated |

At ₹9/min (~$0.11) overage, gross margin ≈ 40% on phone calls and ≈ 65% on web calls.

## Cost-reduction levers (in order of impact)
1. **TTS:** cache fixed phrases (greetings, fillers, confirmations); negotiate volume; at very large
   scale (> ~1M min/month) self-host an open TTS model on GPUs.
2. **Telephony:** SIP trunks with Indian carriers instead of retail CPaaS; voicemail detection
   to hang up early.
3. **STT:** volume pricing; self-host Whisper large-v3-turbo on GPUs at scale.
4. **LLM (small already):** `gpt-oss-20b` for post-call analysis; prompt caching where supported;
   keep prompts lean (we already strip schema titles and return 3 chunks, not 4).
5. **Embeddings:** already $0 (local model).
