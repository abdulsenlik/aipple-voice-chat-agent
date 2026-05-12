"""
Aipple Unified Agent: RAG Retrieval Tester
Usage:
  python test_retrieval.py --tenant aipple --test-suite
  python test_retrieval.py --tenant aipple --query "What does Aipple do?"
  python test_retrieval.py --tenant aipple --interactive
"""
import os, sys, time, argparse, json
from supabase import create_client
import cohere

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "")
EMBED_MODEL = "embed-v4.0"

def get_clients():
    sb = create_client(SUPABASE_URL, SUPABASE_KEY)
    co = cohere.ClientV2(api_key=COHERE_API_KEY)
    return sb, co

def get_tenant_id(sb, slug):
    result = sb.table("tenants").select("id").eq("slug", slug).single().execute()
    return result.data["id"]

def embed_query(co, text):
    response = co.embed(texts=[text], model=EMBED_MODEL, input_type="search_query", embedding_types=["float"], output_dimension=1024)
    return response.embeddings.float[0]

def search(sb, tenant_id, query, query_embedding, channel="web", top_k=5):
    result = sb.rpc("hybrid_search", {
        "query_text": query, "query_embedding": query_embedding,
        "p_tenant_id": tenant_id, "p_channel": channel, "p_top_k": top_k,
    }).execute()
    return result.data

def print_results(results, query, elapsed_ms):
    print(f"\n{'='*60}\nQUERY: {query}\nTIME: {elapsed_ms:.0f}ms | RESULTS: {len(results)}\n{'='*60}")
    for i, r in enumerate(results):
        print(f"\n--- Result {i+1} ---")
        print(f"  Source:     {r.get('source_title', 'N/A')}")
        print(f"  Modality:   {r.get('modality', 'N/A')}")
        print(f"  RRF Score:  {r.get('rrf_score', 0):.4f}")
        print(f"  Vec Sim:    {r.get('similarity_score', 0):.4f}")
        content = r.get("content", "")
        if len(content) > 300:
            content = content[:300] + "..."
        print(f"  Content:    {content}")
        if r.get("media_url"):
            print(f"  Media URL:  {r['media_url']}")
    print()

def run_test_suite(sb, co, tenant_id):
    test_queries = [
        ("What does Aipple do?", "web"),
        ("How much does it cost?", "phone"),
        ("Can I book a demo?", "whatsapp"),
        ("Do you work with dentists?", "web"),
        ("What results can I expect?", "phone"),
        ("Is there a contract?", "sms"),
        ("How does the AI agent work?", "web"),
        ("What languages do you support?", "phone"),
    ]
    print("\n" + "="*60 + "\nRUNNING TEST SUITE\n" + "="*60)
    total_time = 0
    for query, channel in test_queries:
        t0 = time.time()
        emb = embed_query(co, query)
        results = search(sb, tenant_id, query, emb, channel=channel, top_k=3)
        elapsed = (time.time() - t0) * 1000
        total_time += elapsed
        top_source = results[0]["source_title"] if results else "NO RESULTS"
        top_score = results[0]["rrf_score"] if results else 0
        status = "PASS" if results and top_score > 0.005 else "FAIL"
        print(f"  [{status}] ({elapsed:5.0f}ms) [{channel:8s}] {query:40s} -> {top_source}")
    avg = total_time / len(test_queries)
    print(f"\n  Average retrieval time: {avg:.0f}ms")
    print(f"  Budget: <200ms for voice | Actual: {'PASS' if avg < 200 else 'NEEDS OPTIMIZATION'}")

def interactive_mode(sb, co, tenant_id):
    print("\nInteractive retrieval mode. Type 'quit' to exit.\n")
    while True:
        try:
            raw = input("query> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if raw.lower() in ("quit", "exit", "q"):
            break
        if not raw:
            continue
        channel = "web"
        top_k = 5
        query = raw
        if "--channel" in raw:
            parts = raw.split("--channel")
            query = parts[0].strip()
            channel = parts[1].strip().split()[0]
        if "--top-k" in raw:
            parts = raw.split("--top-k")
            query = parts[0].strip()
            top_k = int(parts[1].strip().split()[0])
        t0 = time.time()
        emb = embed_query(co, query)
        results = search(sb, tenant_id, query, emb, channel=channel, top_k=top_k)
        elapsed = (time.time() - t0) * 1000
        print_results(results, query, elapsed)

def main():
    parser = argparse.ArgumentParser(description="Test Aipple RAG retrieval")
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--query", help="Search query")
    parser.add_argument("--channel", default="web", choices=["web", "phone", "whatsapp", "sms"])
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--test-suite", action="store_true")
    parser.add_argument("--interactive", action="store_true")
    args = parser.parse_args()

    sb, co = get_clients()
    tenant_id = get_tenant_id(sb, args.tenant)

    if args.test_suite:
        run_test_suite(sb, co, tenant_id)
    elif args.interactive:
        interactive_mode(sb, co, tenant_id)
    elif args.query:
        t0 = time.time()
        emb = embed_query(co, args.query)
        results = search(sb, tenant_id, args.query, emb, channel=args.channel, top_k=args.top_k)
        elapsed = (time.time() - t0) * 1000
        print_results(results, args.query, elapsed)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()