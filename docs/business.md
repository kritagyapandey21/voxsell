# Business Case

## Problem
1. **Slow lead response kills conversion.** Inbound leads go cold in minutes; the widely cited
   HBR lead-response study found firms that responded within an hour were ~7× more likely to
   qualify the lead than those that waited longer, yet most companies take hours.
2. **SDRs are expensive and don't scale with spikes.** A campaign that produces 2,000 leads on
   Monday can't be called the same day by a team of three.
3. **Leads arrive after hours and on weekends.** Nobody calls them until Monday morning.
4. **India-specific:** many SMB buyers prefer Hindi or Hinglish; most voice bots handle English only.

## Target customer
- **Primary:** Indian B2B SaaS and service companies with **500–10,000 inbound leads/month**
  (accounting/HR/edtech software, agencies, financial services), with an existing sales team
  that wants qualified demos, not raw leads.
- **Buyer:** Head of Sales / Growth. **User:** SDR managers and AEs who live in the CRM.

## ROI example (illustrative)
A company gets 2,000 inbound leads/month; today SDRs reach 50% within a day and book 8% of
leads → 160 demos.
With VoxSell every lead is called within ~1 minute, 24/7. Even a modest lift, reaching 85% and
booking 11%, gives **220 demos (+60/month)**. If 20% of demos close at ₹60K ACV, that's
+12 deals ≈ **₹7.2 lakh new ARR per month**, against ~4,000 call-minutes ≈ **₹25–30K/month**
in usage. The SDR team shifts from dialing to running demos.

## Competitors
| Player | What it is | Gap VoxSell fills |
|---|---|---|
| Vapi, Retell AI, Bland AI | developer voice-agent platforms, priced per minute | You still build the CRM, qualification logic, booking and analytics yourself |
| Air.ai, Synthflow | no-code AI callers | Generic; weak Hindi/Hinglish; limited grounding guarantees |
| Salesforce Agentforce, HubSpot Breeze | CRM-native AI agents | Enterprise pricing, US-first, voice is secondary |
| Indian CPaaS / IVR (Exotel, Ozonetel, Knowlarity) | telephony + IVR | Scripted menus, not conversational agents |

## Differentiation
1. **Agent + CRM in one product:** calls, transcripts, BANT scores, bookings, tasks and follow-up
   emails land in the pipeline automatically, with adapters to sync to HubSpot/Salesforce.
2. **Hindi / Hinglish first:** per-turn language detection, replies in the lead's language, a
   multilingual retrieval model (Hindi questions retrieve correctly: 2/2 vs 0/2 before).
3. **Trust guarantees, not just prompts:** a price guardrail (it can't speak an ungrounded ₹
   or % figure), a relevance gate (honest "a specialist will follow up"), and safety nets (no
   hanging up mid-booking; every promise becomes a CRM task). Each one exists because a real-model
   test found the bug.
4. **Measured quality:** a persona simulator with pass rates and a retrieval eval with a held-out set,
   so every prompt or model change is tested before it reaches customers.
5. **Cost:** ~$0.20 per 3-minute phone call; the LLM is ~2% of that thanks to Groq + local embeddings.
6. **India compliance by design:** DPDP consent, DND scrubbing, in-region data.

## Go-to-market
1. **Wedge:** inbound speed-to-lead for Indian SaaS: "every form fill gets a call in 60 seconds".
   Self-serve setup: upload pricing/FAQ docs, connect calendar, embed the form webhook.
2. **Channels:** founder-led sales to SaaS communities (SaaSBoomi), partnerships with CRM
   consultants and HubSpot/Zoho implementation partners, content showing before/after demo rates.
3. **Pricing:** usage-based tiers (see costs.md) with a 14-day pilot on the customer's own leads,
   success measured in demos booked.
4. **Expansion:** outbound re-engagement of old leads, renewal/collections calls, WhatsApp follow-ups,
   more Indian languages (Tamil, Telugu, Marathi).
