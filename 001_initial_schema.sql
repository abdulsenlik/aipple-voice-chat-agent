-- ============================================================
-- AIPPLE UNIFIED AI AGENT: SUPABASE MIGRATION
-- Run this in Supabase SQL Editor (Dashboard > SQL Editor)
-- Order matters. Run top to bottom.
-- ============================================================

-- 1. EXTENSIONS
create extension if not exists vector;
create extension if not exists pg_trgm;
create extension if not exists "uuid-ossp";

-- 2. TENANTS (one row per client)
create table if not exists tenants (
  id              uuid primary key default uuid_generate_v4(),
  name            text not null,
  slug            text not null unique,
  ghl_location_id text,
  ghl_pit         text,
  vapi_assistant_id text,
  twilio_number   text,
  twilio_sid      text,
  wa_phone_id     text,
  wa_waba_id      text,
  tier            text default 'essentials' check (tier in ('essentials', 'pro', 'scale', 'enterprise')),
  settings        jsonb default '{}',
  active          boolean default true,
  created_at      timestamptz default now(),
  updated_at      timestamptz default now()
);
-- Aipple's own tenant (your demo)
insert into tenants (name, slug, ghl_location_id, tier)
values ('Aipple', 'aipple', '2IQDA8icRmaGsPt65vIE', 'pro')
on conflict (slug) do nothing;

-- 3. CONTACTS (unified across channels)
create table if not exists contacts (
  id              uuid primary key default uuid_generate_v4(),
  tenant_id       uuid not null references tenants(id) on delete cascade,
  full_name       text,
  phones          text[] default '{}',
  emails          text[] default '{}',
  apple_ids       text[] default '{}',
  ghl_contact_id  text,
  lead_source     text,
  tags            text[] default '{}',
  custom_fields   jsonb default '{}',
  created_at      timestamptz default now(),
  updated_at      timestamptz default now()
);

create index idx_contacts_tenant on contacts(tenant_id);
create index idx_contacts_phones on contacts using gin(phones);
create index idx_contacts_emails on contacts using gin(emails);
create index idx_contacts_ghl on contacts(ghl_contact_id);

-- 4. CONVERSATIONS
create table if not exists conversations (
  id              uuid primary key default uuid_generate_v4(),
  tenant_id       uuid not null references tenants(id) on delete cascade,
  contact_id      uuid not null references contacts(id) on delete cascade,
  status          text default 'active' check (status in ('active', 'paused', 'closed', 'escalated')),
  last_channel    text,
  summary         text,
  outcome         text,
  last_active_at  timestamptz default now(),
  created_at      timestamptz default now()
);

create index idx_conv_tenant on conversations(tenant_id);
create index idx_conv_contact on conversations(contact_id);
create index idx_conv_active on conversations(tenant_id, status) where status = 'active';

-- 5. MESSAGES
create table if not exists messages (
  id              uuid primary key default uuid_generate_v4(),
  conversation_id uuid not null references conversations(id) on delete cascade,
  channel         text not null,
  direction       text not null check (direction in ('inbound', 'outbound')),
  modality        text not null check (modality in ('text', 'voice', 'image', 'audio', 'video', 'document')),
  content         text,
  media_url       text,
  tool_calls      jsonb,
  tokens_in       integer,
  tokens_out      integer,
  model_used      text,
  latency_ms      integer,
  ts              timestamptz default now()
);

create index idx_msg_conv on messages(conversation_id);
create index idx_msg_ts on messages(conversation_id, ts desc);
-- 6. MEMORY FACTS
create table if not exists memory_facts (
  id              uuid primary key default uuid_generate_v4(),
  contact_id      uuid not null references contacts(id) on delete cascade,
  tenant_id       uuid not null references tenants(id) on delete cascade,
  fact            text not null,
  category        text,
  source_msg_id   uuid references messages(id),
  importance      integer default 5 check (importance between 1 and 10),
  expires_at      timestamptz,
  created_at      timestamptz default now()
);

create index idx_facts_contact on memory_facts(contact_id);
create index idx_facts_tenant on memory_facts(tenant_id);

-- 7. KB CHUNKS (the multimodal knowledge base)
create table if not exists kb_chunks (
  id              uuid primary key default uuid_generate_v4(),
  tenant_id       uuid not null references tenants(id) on delete cascade,
  source_id       text not null,
  source_title    text,
  modality        text not null check (modality in ('text', 'image', 'audio_tx', 'video_tx', 'video_frame')),
  channel_scope   text[] not null default array['web', 'phone', 'whatsapp', 'sms'],
  content         text,
  media_url       text,
  media_meta      jsonb default '{}',
  chunk_index     integer default 0,
  token_count     integer,
  embedding       vector(1024),
  created_at      timestamptz default now()
);

alter table kb_chunks
  add column if not exists bm25_tsv tsvector
  generated always as (to_tsvector('english', coalesce(content, ''))) stored;

create index idx_kb_tenant on kb_chunks(tenant_id);
create index idx_kb_tenant_modality on kb_chunks(tenant_id, modality);
create index idx_kb_source on kb_chunks(tenant_id, source_id);
create index idx_kb_bm25 on kb_chunks using gin(bm25_tsv);
create index idx_kb_embedding on kb_chunks using hnsw (embedding vector_cosine_ops)
  with (m = 16, ef_construction = 64);

-- 8. USAGE LOGS
create table if not exists usage_logs (
  id              uuid primary key default uuid_generate_v4(),
  tenant_id       uuid not null references tenants(id) on delete cascade,
  date            date not null default current_date,
  channel         text not null,
  minutes_used    numeric(10,2) default 0,
  messages_sent   integer default 0,
  llm_tokens_in   integer default 0,
  llm_tokens_out  integer default 0,
  cost_estimate   numeric(10,4) default 0,
  created_at      timestamptz default now(),
  unique(tenant_id, date, channel)
);

create index idx_usage_tenant_date on usage_logs(tenant_id, date desc);
-- 9. ROW LEVEL SECURITY
alter table contacts enable row level security;
alter table conversations enable row level security;
alter table messages enable row level security;
alter table memory_facts enable row level security;
alter table kb_chunks enable row level security;
alter table usage_logs enable row level security;

create policy tenant_isolation_contacts on contacts
  for all using (tenant_id = current_setting('app.current_tenant', true)::uuid);

create policy tenant_isolation_conversations on conversations
  for all using (tenant_id = current_setting('app.current_tenant', true)::uuid);

create policy tenant_isolation_kb on kb_chunks
  for all using (tenant_id = current_setting('app.current_tenant', true)::uuid);

create policy tenant_isolation_facts on memory_facts
  for all using (tenant_id = current_setting('app.current_tenant', true)::uuid);

create policy tenant_isolation_usage on usage_logs
  for all using (tenant_id = current_setting('app.current_tenant', true)::uuid);

-- 10. HELPER FUNCTIONS
create or replace function set_tenant(tid uuid)
returns void as $$
begin
  perform set_config('app.current_tenant', tid::text, false);
end;
$$ language plpgsql security definer;

-- Hybrid search (BM25 + vector, Reciprocal Rank Fusion)
create or replace function hybrid_search(
  query_text text,
  query_embedding vector(1024),
  p_tenant_id uuid,
  p_channel text default 'web',
  p_top_k integer default 5,
  p_rrf_k integer default 60
)
returns table (
  id uuid,
  content text,
  modality text,
  media_url text,
  media_meta jsonb,
  source_title text,
  similarity_score float,
  bm25_rank float,
  rrf_score float
) as $$
begin
  return query
  with
  vec_results as (
    select
      kb.id, kb.content, kb.modality, kb.media_url, kb.media_meta, kb.source_title,
      1 - (kb.embedding <=> query_embedding) as sim_score,
      row_number() over (order by kb.embedding <=> query_embedding) as vec_rank
    from kb_chunks kb
    where kb.tenant_id = p_tenant_id and p_channel = any(kb.channel_scope)
    order by kb.embedding <=> query_embedding
    limit 20
  ),
  bm25_results as (
    select
      kb.id, kb.content, kb.modality, kb.media_url, kb.media_meta, kb.source_title,
      ts_rank_cd(kb.bm25_tsv, websearch_to_tsquery('english', query_text)) as bm25_score,
      row_number() over (order by ts_rank_cd(kb.bm25_tsv, websearch_to_tsquery('english', query_text)) desc) as bm25_rank
    from kb_chunks kb
    where kb.tenant_id = p_tenant_id and p_channel = any(kb.channel_scope)
      and kb.bm25_tsv @@ websearch_to_tsquery('english', query_text)
    order by bm25_score desc
    limit 20
  ),
  combined as (
    select
      coalesce(v.id, b.id) as id,
      coalesce(v.content, b.content) as content,
      coalesce(v.modality, b.modality) as modality,
      coalesce(v.media_url, b.media_url) as media_url,
      coalesce(v.media_meta, b.media_meta) as media_meta,
      coalesce(v.source_title, b.source_title) as source_title,
      coalesce(v.sim_score, 0) as similarity_score,
      coalesce(b.bm25_score, 0) as bm25_rank,
      coalesce(1.0 / (p_rrf_k + v.vec_rank), 0) +
      coalesce(1.0 / (p_rrf_k + b.bm25_rank), 0) as rrf_score
    from vec_results v
    full outer join bm25_results b on v.id = b.id
  )
  select combined.id, combined.content, combined.modality, combined.media_url,
         combined.media_meta, combined.source_title, combined.similarity_score,
         combined.bm25_rank, combined.rrf_score
  from combined
  order by combined.rrf_score desc
  limit p_top_k;
end;
$$ language plpgsql;
-- Contact resolution function
create or replace function resolve_contact(
  p_tenant_id uuid,
  p_phone text default null,
  p_email text default null,
  p_name text default null,
  p_source text default 'unknown'
)
returns uuid as $$
declare
  v_contact_id uuid;
begin
  if p_phone is not null then
    select id into v_contact_id from contacts
    where tenant_id = p_tenant_id and p_phone = any(phones) limit 1;
  end if;
  if v_contact_id is null and p_email is not null then
    select id into v_contact_id from contacts
    where tenant_id = p_tenant_id and p_email = any(emails) limit 1;
  end if;
  if v_contact_id is null then
    insert into contacts (tenant_id, full_name, phones, emails, lead_source)
    values (
      p_tenant_id, coalesce(p_name, 'Unknown'),
      case when p_phone is not null then array[p_phone] else '{}' end,
      case when p_email is not null then array[p_email] else '{}' end,
      p_source
    ) returning id into v_contact_id;
  end if;
  return v_contact_id;
end;
$$ language plpgsql security definer;

-- 11. UPDATED_AT TRIGGER
create or replace function update_updated_at()
returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

create trigger trg_tenants_updated
  before update on tenants for each row execute function update_updated_at();
create trigger trg_contacts_updated
  before update on contacts for each row execute function update_updated_at();