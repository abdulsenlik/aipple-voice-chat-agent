"""
Aipple Unified Agent: Knowledge Base Ingestion Pipeline
========================================================
Usage:
  python ingest.py --tenant aipple --source-type demo
  python ingest.py --tenant aipple --source-type url --source "https://aipple.app"
  python ingest.py --tenant aipple --source-type sitemap --source "https://aipple.app/sitemap.xml"
  python ingest.py --tenant aipple --source-type pdf --source ./brochure.pdf
  python ingest.py --tenant aipple --source-type audio --source ./training.mp3
  python ingest.py --tenant aipple --source-type video --source ./demo.mp4
  python ingest.py --tenant aipple --source-type image --source ./product.jpg

Requirements: pip install -r requirements.txt
"""

import os, sys, json, hashlib, argparse, re
from typing import Optional
from pathlib import Path
from datetime import datetime

import httpx
import tiktoken
from bs4 import BeautifulSoup
from supabase import create_client
import cohere

# ============================================================
# CONFIG
# ============================================================
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "")
DEEPGRAM_API_KEY = os.environ.get("DEEPGRAM_API_KEY", "")

CHUNK_SIZE = 512
CHUNK_OVERLAP = 50
EMBED_BATCH_SIZE = 96
EMBED_MODEL = "embed-v4.0"
EMBED_DIMS = 1024

_enc = tiktoken.get_encoding("cl100k_base")
def get_supabase():
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("ERROR: Set SUPABASE_URL and SUPABASE_SERVICE_KEY env vars")
        sys.exit(1)
    return create_client(SUPABASE_URL, SUPABASE_KEY)

def get_cohere():
    if not COHERE_API_KEY:
        print("ERROR: Set COHERE_API_KEY env var")
        sys.exit(1)
    return cohere.ClientV2(api_key=COHERE_API_KEY)

def embed_texts(texts: list[str], input_type: str = "search_document") -> list[list[float]]:
    co = get_cohere()
    all_embeddings = []
    for i in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[i:i + EMBED_BATCH_SIZE]
        response = co.embed(
            texts=batch, model=EMBED_MODEL,
            input_type=input_type, embedding_types=["float"],
            output_dimension=EMBED_DIMS,
        )
        all_embeddings.extend(response.embeddings.float)
        print(f"  embedded {min(i + EMBED_BATCH_SIZE, len(texts))}/{len(texts)} chunks")
    return all_embeddings

def count_tokens(text: str) -> int:
    return len(_enc.encode(text))

def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    tokens = _enc.encode(text)
    chunks = []
    start = 0
    while start < len(tokens):
        end = start + chunk_size
        chunk_tokens = tokens[start:end]
        chunk_str = _enc.decode(chunk_tokens)
        if end < len(tokens):
            last_period = chunk_str.rfind('. ')
            last_newline = chunk_str.rfind('\n')
            break_point = max(last_period, last_newline)
            if break_point > len(chunk_str) * 0.5:
                chunk_str = chunk_str[:break_point + 1].strip()
                actual_tokens = len(_enc.encode(chunk_str))
                end = start + actual_tokens
        if chunk_str.strip():
            chunks.append(chunk_str.strip())
        start = end - overlap
    return chunks

# ============================================================
# SOURCE EXTRACTORS
# ============================================================
def extract_url(url: str) -> tuple[str, str]:
    print(f"  fetching: {url}")
    resp = httpx.get(url, follow_redirects=True, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()
    title = soup.title.string if soup.title else url
    text = soup.get_text(separator="\n", strip=True)
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r' {2,}', ' ', text)
    return text, title.strip()

def extract_sitemap(sitemap_url: str) -> list[str]:
    print(f"  parsing sitemap: {sitemap_url}")
    resp = httpx.get(sitemap_url, follow_redirects=True, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "xml")
    urls = [loc.text for loc in soup.find_all("loc")]
    print(f"  found {len(urls)} URLs in sitemap")
    return urls

def extract_pdf(filepath: str) -> tuple[str, str]:
    from PyPDF2 import PdfReader
    reader = PdfReader(filepath)
    text = ""
    for page in reader.pages:
        page_text = page.extract_text()
        if page_text:
            text += page_text + "\n\n"
    title = Path(filepath).stem.replace("-", " ").replace("_", " ").title()
    return text.strip(), title

def extract_text_file(filepath: str) -> tuple[str, str]:
    text = Path(filepath).read_text(encoding="utf-8")
    title = Path(filepath).stem.replace("-", " ").replace("_", " ").title()
    return text.strip(), title

def transcribe_audio(filepath: str) -> tuple[str, dict]:
    from deepgram import DeepgramClient, PrerecordedOptions
    dg = DeepgramClient(DEEPGRAM_API_KEY)
    with open(filepath, "rb") as f:
        source = {"buffer": f.read()}
    options = PrerecordedOptions(
        model="nova-3", smart_format=True, utterances=True,
        diarize=True, punctuate=True,
    )
    print(f"  transcribing audio: {filepath}")
    response = dg.listen.rest.v("1").transcribe_file(source, options)
    transcript = response.results.channels[0].alternatives[0].transcript
    utterances = []
    if response.results.utterances:
        for utt in response.results.utterances:
            utterances.append({"text": utt.transcript, "start": utt.start, "end": utt.end, "speaker": utt.speaker})
    meta = {"duration_sec": response.metadata.duration if response.metadata else 0, "speakers": len(set(u.get("speaker", 0) for u in utterances))}
    return transcript, meta

def extract_video_keyframes(filepath: str, interval_sec: int = 5) -> list[str]:
    import subprocess, tempfile
    output_dir = tempfile.mkdtemp(prefix="aipple_frames_")
    cmd = ["ffmpeg", "-i", filepath, "-vf", f"fps=1/{interval_sec}", "-q:v", "2", f"{output_dir}/frame_%04d.jpg"]
    print(f"  extracting keyframes every {interval_sec}s...")
    subprocess.run(cmd, capture_output=True, check=True)
    frames = sorted(Path(output_dir).glob("frame_*.jpg"))
    print(f"  extracted {len(frames)} keyframes")
    return [str(f) for f in frames]
# ============================================================
# MAIN INGESTION LOGIC
# ============================================================
def ingest_chunks(supabase, tenant_id, source_id, source_title, chunks, modality="text", channel_scope=None, media_urls=None, media_metas=None):
    if not chunks:
        print("  no chunks to ingest")
        return
    if channel_scope is None:
        channel_scope = ["web", "phone", "whatsapp", "sms"]
    print(f"  embedding {len(chunks)} chunks...")
    embeddings = embed_texts(chunks)
    rows = []
    for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
        row = {"tenant_id": tenant_id, "source_id": source_id, "source_title": source_title, "modality": modality, "channel_scope": channel_scope, "content": chunk, "chunk_index": i, "token_count": count_tokens(chunk), "embedding": emb}
        if media_urls and i < len(media_urls):
            row["media_url"] = media_urls[i]
        if media_metas and i < len(media_metas):
            row["media_meta"] = media_metas[i]
        rows.append(row)
    BATCH = 50
    for i in range(0, len(rows), BATCH):
        batch = rows[i:i + BATCH]
        supabase.table("kb_chunks").insert(batch).execute()
        print(f"  inserted {min(i + BATCH, len(rows))}/{len(rows)} rows")
    print(f"  done: {len(rows)} chunks ingested for '{source_title}'")

def get_tenant_id(supabase, slug):
    result = supabase.table("tenants").select("id").eq("slug", slug).single().execute()
    return result.data["id"]

def source_already_ingested(supabase, tenant_id, source_id):
    result = supabase.table("kb_chunks").select("id").eq("tenant_id", tenant_id).eq("source_id", source_id).limit(1).execute()
    return len(result.data) > 0

def ingest_url(supabase, tenant_id, url, force=False):
    source_id = f"url:{url}"
    if not force and source_already_ingested(supabase, tenant_id, source_id):
        print(f"  skipping (already ingested): {url}")
        return
    text, title = extract_url(url)
    if not text or count_tokens(text) < 20:
        print(f"  skipping (too little content): {url}")
        return
    chunks = chunk_text(text)
    ingest_chunks(supabase, tenant_id, source_id, title, chunks)

def ingest_sitemap(supabase, tenant_id, sitemap_url, force=False):
    urls = extract_sitemap(sitemap_url)
    for i, url in enumerate(urls):
        print(f"\n[{i+1}/{len(urls)}] {url}")
        try:
            ingest_url(supabase, tenant_id, url, force)
        except Exception as e:
            print(f"  ERROR: {e}")

def ingest_text(supabase, tenant_id, filepath, force=False):
    source_id = f"file:{Path(filepath).name}"
    if not force and source_already_ingested(supabase, tenant_id, source_id):
        print(f"  skipping (already ingested): {filepath}")
        return
    text, title = extract_text_file(filepath)
    chunks = chunk_text(text)
    ingest_chunks(supabase, tenant_id, source_id, title, chunks)

def ingest_pdf(supabase, tenant_id, filepath, force=False):
    source_id = f"pdf:{Path(filepath).name}"
    if not force and source_already_ingested(supabase, tenant_id, source_id):
        print(f"  skipping (already ingested): {filepath}")
        return
    text, title = extract_pdf(filepath)
    chunks = chunk_text(text)
    ingest_chunks(supabase, tenant_id, source_id, title, chunks)

def ingest_audio(supabase, tenant_id, filepath, force=False):
    source_id = f"audio:{Path(filepath).name}"
    if not force and source_already_ingested(supabase, tenant_id, source_id):
        print(f"  skipping (already ingested): {filepath}")
        return
    transcript, meta = transcribe_audio(filepath)
    title = Path(filepath).stem.replace("-", " ").replace("_", " ").title()
    chunks = chunk_text(transcript, chunk_size=256, overlap=30)
    media_metas = [{"duration_sec": meta["duration_sec"], "speakers": meta["speakers"]}] * len(chunks)
    ingest_chunks(supabase, tenant_id, source_id, title, chunks, modality="audio_tx", media_metas=media_metas)

def ingest_video(supabase, tenant_id, filepath, force=False):
    source_id = f"video:{Path(filepath).name}"
    if not force and source_already_ingested(supabase, tenant_id, source_id):
        print(f"  skipping (already ingested): {filepath}")
        return
    title = Path(filepath).stem.replace("-", " ").replace("_", " ").title()
    print("  step 1/2: transcribing audio track...")
    transcript, meta = transcribe_audio(filepath)
    if transcript:
        chunks = chunk_text(transcript, chunk_size=256, overlap=30)
        media_metas = [{"duration_sec": meta["duration_sec"]}] * len(chunks)
        ingest_chunks(supabase, tenant_id, source_id, title, chunks, modality="video_tx", media_metas=media_metas)
    print("  step 2/2: extracting keyframes...")
    try:
        frames = extract_video_keyframes(filepath, interval_sec=5)
        if frames:
            print(f"  {len(frames)} keyframes extracted (upload to Supabase Storage manually)")
    except Exception as e:
        print(f"  keyframe extraction skipped: {e}")

def ingest_image(supabase, tenant_id, filepath, alt_text="", force=False):
    source_id = f"image:{Path(filepath).name}"
    if not force and source_already_ingested(supabase, tenant_id, source_id):
        print(f"  skipping (already ingested): {filepath}")
        return
    title = alt_text or Path(filepath).stem.replace("-", " ").replace("_", " ").title()
    content = alt_text or f"Image: {title}"
    ingest_chunks(supabase, tenant_id, source_id, title, [content], modality="image", channel_scope=["web", "whatsapp"], media_urls=[filepath])

def ingest_manual_entries(supabase, tenant_id, entries):
    for entry in entries:
        source_id = f"manual:{hashlib.md5(entry['title'].encode()).hexdigest()[:8]}"
        chunks = chunk_text(entry["content"])
        ingest_chunks(supabase, tenant_id, source_id, entry["title"], chunks)
# ============================================================
# AIPPLE DEMO CONTENT
# ============================================================
AIPPLE_DEMO_CONTENT = [
    {"title": "What is Aipple", "content": "Aipple is an AI marketing agency that builds and deploys AI agents for medium and high-ticket service businesses. We replace or augment your front desk, sales team, and customer support with AI that works 24/7 across phone, website, WhatsApp, and SMS.\n\nOur AI agents answer calls, qualify leads, book appointments, follow up with prospects, and never miss a customer inquiry. They sound natural, know your business inside and out, and integrate directly with your CRM and calendar.\n\nAipple was founded by Abdul Senlik, a Chicago-based entrepreneur and software engineer who has built AI systems for businesses ranging from roofing companies to insurance agencies to furniture brands."},
    {"title": "Pricing and Packages", "content": "Aipple offers three pricing tiers:\n\nEssentials at $500 per month: includes 1,500 AI agent minutes, phone and website voice widget, WhatsApp text and SMS, Deepgram voice quality, appointment booking and lead qualification, GHL CRM integration, and a one-time $1,000 setup fee.\n\nPro at $1,500 per month: includes 5,000 AI agent minutes, all Essentials features plus premium ElevenLabs voice quality, advanced objection handling with Claude Sonnet, priority support, and a one-time $2,000 setup fee.\n\nScale at $3,000 per month: includes 10,000 AI agent minutes, all Pro features plus custom voice cloning, multi-agent handoffs, dedicated infrastructure, analytics dashboard, and a one-time $3,000 setup fee.\n\nAll tiers include overage billing at $0.25-0.35 per additional minute. Setup fees are waived with a 6-month commitment."},
    {"title": "How Aipple AI Agents Work", "content": "Aipple AI agents work by connecting four channels to one shared brain and one shared knowledge base.\n\nWhen a customer calls your business number, the AI agent answers instantly. It knows your services, your pricing, your availability. It can check your calendar in real-time, book appointments, qualify leads by asking about their budget and timeline, and hand off to a human when needed.\n\nThe same AI brain handles your website voice widget. Visitors click a button on your site, speak naturally, and get instant answers about your business.\n\nWhatsApp and SMS work the same way. Customers can text your business and get intelligent, contextual responses. The AI knows if this customer called yesterday, what they discussed, and picks up right where they left off.\n\nEverything syncs to your CRM. Every call transcript, every lead captured, every appointment booked automatically appears in your GoHighLevel pipeline."},
    {"title": "Industries Served", "content": "Aipple serves medium and high-ticket service businesses with a lifetime customer value of $2,000 or more. Our strongest verticals include:\n\nHome services: roofing, remodeling, HVAC, plumbing, electrical, landscaping, painting. These businesses get 50-200 inbound calls per month and most go unanswered. Our AI agents capture every lead.\n\nDental practices: appointment booking, insurance verification questions, new patient intake.\n\nMed spas and aesthetic clinics: consultation booking, treatment FAQs, pricing inquiries, follow-up reminders.\n\nLaw firms: intake screening, appointment scheduling, practice area routing, after-hours coverage.\n\nInsurance agencies: policy questions, quote requests, claims routing, renewal reminders.\n\nReal estate: showing scheduling, property inquiries, buyer qualification."},
    {"title": "Results and ROI", "content": "Aipple AI agents deliver measurable results within the first 30 days:\n\nMissed call recovery: businesses that were missing 40-60% of inbound calls now capture 100% with 24/7 AI coverage.\n\nSpeed to lead: instead of calling back in 4-6 hours, leads get an instant response. Speed to lead is the number one factor in conversion rates.\n\nAppointment booking rate: AI agents book 2-3x more appointments than voicemail or missed calls because they respond immediately and conversationally.\n\nCost savings: a full-time receptionist costs $3,000-4,000 per month in salary alone. Aipple Essentials at $500 per month replaces or augments that role at a fraction of the cost.\n\nStaff efficiency: your team stops answering repetitive calls (directions, hours, pricing) and focuses on high-value work."},
    {"title": "Frequently Asked Questions", "content": "Does the AI sound robotic? No. Aipple uses premium text-to-speech technology that sounds natural and conversational. On our Pro and Scale tiers, we use ElevenLabs which is indistinguishable from a human in most cases.\n\nCan the AI handle complex questions? Yes. The AI is trained on your specific business knowledge.\n\nHow long does setup take? Typical setup takes 1-2 weeks.\n\nWhat if a customer wants to talk to a human? The AI can warm-transfer to your team during business hours or take a message after hours.\n\nDo you support multiple languages? Yes. Our AI agents support 70+ languages.\n\nWhat CRM do you use? We deploy on GoHighLevel (GHL). If you already use GHL, we integrate directly.\n\nIs there a contract? Month-to-month by default. We offer a 6-month commitment option that waives the setup fee.\n\nCan I try it before buying? Yes. Call our demo line or try the voice widget on our website."},
    {"title": "Booking a Demo", "content": "To book a demo or consultation with Aipple:\n\nYou can speak with our AI agent right now using the voice widget on this website. Ask it anything about our services.\n\nYou can also call our demo line to experience a live AI phone agent.\n\nTo schedule a strategy call with Abdul, our founder, you can ask the AI agent to book an appointment and it will check real-time availability on our calendar.\n\nDuring a strategy call, we will audit your current lead capture and phone handling process, identify how many leads you are missing, calculate the ROI of AI agents for your specific business, and build a custom deployment plan.\n\nThere is no pressure and no commitment required for the initial call."},
]

# ============================================================
# CLI
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="Aipple KB Ingestion Pipeline")
    parser.add_argument("--tenant", required=True, help="Tenant slug (e.g., 'aipple')")
    parser.add_argument("--source-type", required=True,
                       choices=["url", "sitemap", "text", "pdf", "audio", "video", "image", "demo"])
    parser.add_argument("--source", help="URL, filepath, or sitemap URL")
    parser.add_argument("--force", action="store_true", help="Re-ingest even if source exists")
    parser.add_argument("--alt-text", default="", help="Alt text for image sources")
    args = parser.parse_args()

    print(f"\n{'='*60}")
    print(f"AIPPLE KB INGESTION")
    print(f"Tenant: {args.tenant} | Source type: {args.source_type}")
    print(f"Source: {args.source or 'built-in demo content'}")
    print(f"{'='*60}\n")

    supabase = get_supabase()
    tenant_id = get_tenant_id(supabase, args.tenant)
    print(f"Tenant ID: {tenant_id}\n")

    if args.source_type == "demo":
        ingest_manual_entries(supabase, tenant_id, AIPPLE_DEMO_CONTENT)
    elif args.source_type == "url":
        ingest_url(supabase, tenant_id, args.source, args.force)
    elif args.source_type == "sitemap":
        ingest_sitemap(supabase, tenant_id, args.source, args.force)
    elif args.source_type == "text":
        ingest_text(supabase, tenant_id, args.source, args.force)
    elif args.source_type == "pdf":
        ingest_pdf(supabase, tenant_id, args.source, args.force)
    elif args.source_type == "audio":
        ingest_audio(supabase, tenant_id, args.source, args.force)
    elif args.source_type == "video":
        ingest_video(supabase, tenant_id, args.source, args.force)
    elif args.source_type == "image":
        ingest_image(supabase, tenant_id, args.source, args.alt_text, args.force)

    print(f"\n{'='*60}\nINGESTION COMPLETE\n{'='*60}\n")

if __name__ == "__main__":
    main()