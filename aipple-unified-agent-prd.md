# AIPPLE UNIFIED AI AGENT: Full Build PRD
## For Claude Code — read this entire document before starting any task

---

## WHAT WE'RE BUILDING

A unified AI agent system for Aipple (AI marketing agency) that powers:
1. Aipple's own live demo (website voice chat, phone, WhatsApp, SMS)
2. Per-client deployments using the same infrastructure with isolated knowledge bases

All 4 channels share ONE backend brain and ONE RAG knowledge base per tenant.

## THE STACK (final decisions, do not change)

| Layer | Tool | Role |
|-------|------|------|
| Voice transport | Vapi.ai | Handles phone calls + website voice widget. WebRTC/SIP. |
| TTS (Essentials) | Deepgram Aura-2 | $0.015/min. Good voice quality. |
| TTS (Pro/Scale) | ElevenLabs Flash v2.5 | $0.045/min. Premium voice quality. |
| STT | Deepgram Nova-3 | $0.008/min. Best value speech-to-text. |
| LLM (primary) | Claude Haiku 4.5 | 80% of turns. Fast, cheap. |
| LLM (complex) | Claude Sonnet 4.6 | 20% of turns. Complex reasoning. |
| Orchestration | n8n (self-hosted) | Channel router. All channels → one brain webhook. |
| Vector DB | Supabase pgvector | Multimodal RAG. Hybrid BM25 + vector search. |
| Embeddings | Cohere Embed v4 | 1024 dims. Unified text + image embedding space. |
| Semantic cache | Upstash Redis | Hot query cache. <50ms retrieval on cache hit. |
| CRM | GoHighLevel | Per-client sub-accounts. Contacts, pipelines, calendars. |
| Telephony | Twilio | Per-client phone numbers. SIP into Vapi. |
| WhatsApp | Meta Cloud API | Direct (not Twilio WABA). Text + eventually voice. |
| SMS | Twilio or GHL native | Simple cases: GHL. Complex: Twilio → n8n. |
| Website | Framer | Vapi widget embedded on client sites. |
| iMessage | SKIPPED in v1 | Sendblue as future $300/mo upsell. |

## ARCHITECTURE DIAGRAM

```
CHANNELS: Website Voice (Vapi Widget) | Phone (Twilio→Vapi) | WhatsApp (Meta Cloud API) | SMS
    ↓ webhooks
n8n CHANNEL ROUTER: normalize → resolve_contact → load_context → brain → dispatch
    ↓
THE BRAIN: Claude Haiku/Sonnet + RAG retrieval + tool execution
    ↓                    ↓                      ↓
Supabase pgvector    Upstash Redis          GHL API
(KB + contacts +     (semantic cache)       (calendar, contacts,
conversations +                              pipeline, booking)
memory_facts)
    ↓
VOICE: Deepgram Nova-3 (STT) + Deepgram Aura-2 or ElevenLabs Flash (TTS)
```

## BUILD PHASES (execute in order)

### PHASE 0: Accounts & API Keys (Day 1)
- Create/verify: Vapi, Twilio, Deepgram, Supabase, Cohere, Anthropic, Meta Business, Upstash Redis
- Store all keys in ~/snlk/Aipple/unified-agent/.env (never commit)
- Test each key with curl before proceeding

### PHASE 1: Database & Knowledge Base (Day 2-3)
- Deploy Supabase schema: tenants, contacts, conversations, messages, memory_facts, kb_chunks, usage_logs
- Enable pgvector, RLS, hybrid_search function, resolve_contact function
- Build ingestion pipeline (Python): URLs, sitemaps, text, PDFs, audio, video, images
- Ingest Aipple demo content (7 articles: pricing, FAQ, industries, how it works, etc.)
- Test retrieval: all queries <200ms, relevant results across channels

### PHASE 2: The Brain (Day 4-5)
- n8n workflow "Aipple Brain v1": webhook → load context → RAG retrieval → Claude → tool exec → respond
- System prompt template (parameterized per tenant, channel-aware)
- Tool functions: check_availability, book_appointment, create_contact, qualify_lead, update_pipeline, transfer_to_human
- Each tool calls GHL API via Private Integration Token
- Test brain in isolation with POST requests

### PHASE 3: Voice Channel (Day 6-8)
- Configure Vapi assistant: custom LLM endpoint → n8n brain webhook
- STT: Deepgram Nova-3. TTS: Deepgram Aura-2 (or ElevenLabs for Pro)
- Connect Twilio number to Vapi
- Embed Vapi widget on Framer site
- Post-call workflow: transcript → summarize → write to GHL + Supabase
- Test: call the number, use the widget, verify end-to-end

### PHASE 4: Text Channels (Day 9-11)
- WhatsApp: Meta Cloud API → n8n /ingress/whatsapp → brain → respond via Cloud API
- SMS: Twilio webhook → n8n /ingress/sms → brain → respond via Twilio
- Cross-channel test: WhatsApp → call → verify shared context via contact_id

### PHASE 5: GHL Integration & Client Template (Day 12-14)
- GHL snapshot template: standard pipeline, custom fields, canonical workflows
- Client onboarding checklist: sub-account → PIT → Twilio number → Vapi assistant → KB ingestion → widget embed
- Per-client cost tracking: usage_logs table, daily aggregation, Telegram alerts

### PHASE 6: Polish & Launch (Week 3)
- Latency optimization: streaming partials, Slow Thinker pre-fetch, VAD tuning
- Error handling: silence, unintelligible speech, tool failures, human transfer, abuse
- Security: RLS verification, key rotation, webhook signature validation
- Demo recordings: phone call, web widget, WhatsApp conversation
- Monitoring: Telegram bot for real-time notifications, daily/weekly reports

### PHASE 7: Scale (Month 2+)
- Vertical templates (home services, dental, med spa, law, insurance)
- Infrastructure scaling triggers at 10/20/30/50 clients
- Self-hosted LiveKit/PipeCat evaluation at 30+ clients

## KEY FILE PATHS

- Project root: ~/snlk/Aipple/unified-agent/
- Supabase migrations: ~/snlk/Aipple/unified-agent/supabase/
- Python scripts: ~/snlk/Aipple/unified-agent/scripts/
- n8n workflow exports: ~/snlk/Aipple/unified-agent/n8n-workflows/
- Vapi configs: ~/snlk/Aipple/unified-agent/vapi-configs/
- Docs: ~/snlk/Aipple/unified-agent/docs/
- Env vars: ~/snlk/Aipple/unified-agent/.env (gitignored)

## GHL SPECIFICS

- Agency location ID: 2IQDA8icRmaGsPt65vIE
- API key pattern: pit-XXXXX (Private Integration Token, per-location scoped)
- Standard pipeline stages: new_lead → audit_sent → call_booked → proposal → closed_won | closed_lost
- Custom fields: business_type, lead_source, last_audit_url, pain_point, budget_band, appointment_preference

## PRICING TIERS

| Tier | Price | Minutes | COGS | Margin |
|------|-------|---------|------|--------|
| Essentials | $500/mo | 1,500 | $143 | 71% |
| Pro | $1,500/mo | 5,000 | $448 | 70% |
| Scale | $3,000/mo | 10,000 | $870 | 71% |

## RULES FOR THIS BUILD

1. All files go in ~/snlk/Aipple/unified-agent/ (canonical path)
2. Python 3.11+ with venv at .venv/
3. Never hardcode API keys. Always read from .env
4. Supabase service_role key for backend operations (bypasses RLS)
5. Every n8n workflow must be exportable as JSON
6. Every Vapi assistant config must be saved as JSON
7. Tenant isolation via tenant_id + RLS everywhere. No exceptions.
8. Claude Haiku 4.5 as default LLM. Sonnet 4.6 only for flagged complex turns.
9. All voice responses under 3 sentences. Text responses can be longer.
10. Test each phase independently before moving to the next.
11. Cohere Embed v4 at 1024 dimensions (not 1536).
12. No ElevenLabs in Essentials tier. Deepgram Aura-2 only.

## CURRENT STATUS

Phase 0: NOT STARTED
Phase 1: FILES CREATED (migration SQL, ingest.py, test_retrieval.py) — needs execution
Phase 2-7: NOT STARTED

## WHAT TO DO NEXT

Start with Phase 0: verify all accounts are created and API keys work.
Then Phase 1: deploy the schema, ingest demo content, verify retrieval.
Ask me which phase to execute.
