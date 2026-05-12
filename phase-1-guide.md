# Phase 1: Database & Knowledge Base — Execution Guide

## Prerequisites
- Supabase project created (https://database.new)
- Cohere API key (https://dashboard.cohere.com)
- Deepgram API key (https://console.deepgram.com) — only for audio/video
- Python 3.11+

## Step 1: Set up environment (15 min)

```bash
cd ~/snlk/Aipple/unified-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r scripts/requirements.txt
cp .env.example .env
# edit .env with your actual keys
```

## Step 2: Deploy database schema (10 min)

1. Open Supabase Dashboard > SQL Editor
2. Copy contents of supabase/001_initial_schema.sql
3. Paste and click Run
4. Verify tables: tenants, contacts, conversations, messages, memory_facts, kb_chunks, usage_logs
5. Verify 'aipple' tenant exists: `select * from tenants where slug = 'aipple';`

## Step 3: Ingest demo content (5 min)

```bash
source .env
python scripts/ingest.py --tenant aipple --source-type demo
```

## Step 4: Ingest your website (5-10 min)

```bash
python scripts/ingest.py --tenant aipple --source-type url --source "https://aipple.app"
```

## Step 5: Run test suite (10 min)

```bash
python scripts/test_retrieval.py --tenant aipple --test-suite
```

All queries should return PASS with <200ms latency.

## Step 6: Interactive testing

```bash
python scripts/test_retrieval.py --tenant aipple --interactive
```

## Checklist
- [ ] Supabase project with pgvector enabled
- [ ] All 7 tables deployed
- [ ] RLS enabled on tenant-scoped tables
- [ ] hybrid_search function working
- [ ] Demo content ingested
- [ ] Test suite passes
- [ ] Retrieval latency under 200ms

Next: Phase 2 (The Brain) — n8n + Claude orchestration layer.