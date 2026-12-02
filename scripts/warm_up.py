"""Warm up a running API before a demo, free of charge (no LLM call): one POST /search per enabled KB.

    .venv\\Scripts\\python scripts\\warm_up.py [--api-url URL] [--api-offline]

start_demo.ps1 runs it as soon as the API answers. The first search loads the bge-small embedder and the
cross-encoder re-ranker (each once per process), so the first question on stage isn't the slow one. Each KB
is searched with its own description from GET /kbs, so nothing here names a KB.

A KB passes when the search returns vector hits (the embedder works and the KB has indexed chunks) and,
with re-ranking on, the cross-encoder was applied. --api-offline says the API was started with
HF_HUB_OFFLINE=1 (start_demo.ps1 does this); then a pass also proves that both models load from the
Hugging Face cache without the network. Without the flag the script says offline loading wasn't tested.

Exit code: 0 every enabled KB passed; 1 something needs attention (printed); 2 the API can't be reached.
"""

import argparse
import sys
import time

from demo_common import DEFAULT_API_URL, ApiClient, ApiClientError

EXIT_OK = 0
EXIT_ATTENTION = 1
EXIT_UNREACHABLE = 2
TOP_N = 5


def warm_up_kb(client, kb, clock=time.monotonic):
    """Search one KB once. Returns (ok, line): ok is False when the KB is not demo-ready."""
    kb_id = kb["kb_id"]
    if not kb.get("enabled", True):
        return False, "{0}: DISABLED on the Operations page, not searched. Enable it before the demo.".format(kb_id)
    if not (kb.get("counts") or {}).get("success"):
        return False, "{0}: no processed documents, nothing to search. Seed it first (scripts\\seed_corpus.py).".format(
            kb_id)
    query = kb.get("description") or kb.get("name") or kb_id
    started = clock()
    try:
        body = client.search(query, kb_ids=[kb_id], top_n=TOP_N)
    except ApiClientError as exc:
        return False, "{0}: /search FAILED ({1}). The embedder may not load offline; see logs\\api.log.".format(
            kb_id, exc.message)
    seconds = clock() - started
    lists = (body.get("results") or {}).get(kb_id) or {}
    vector_hits = len(lists.get("vector") or [])
    keyword_hits = len(lists.get("keyword") or [])
    if not vector_hits:
        return False, "{0}: /search returned no vector hits: the embedder or the {0} index isn't working.".format(kb_id)
    info = body.get("rerank") or {}
    counts = "{0} vector + {1} keyword hits, {2:.1f} s".format(vector_hits, keyword_hits, seconds)
    if info.get("applied"):
        return True, "{0}: OK, {1}, re-ranked by {2} in {3:,.0f} ms.".format(
            kb_id, counts, info.get("model") or "the cross-encoder", info.get("latency_ms") or 0)
    if info.get("error"):
        details = info["error"].get("details") or info["error"].get("message")
        return False, ("{0}: {1}, but re-ranking FAILED ({2}): /ask will use the RRF order. Is the cross-encoder "
                       "cached? Start once without HF_HUB_OFFLINE to download it.").format(kb_id, counts, details)
    return False, "{0}: {1}, but re-ranking is OFF (RERANK_ENABLED=false in .env); the demo expects it on.".format(
        kb_id, counts)


def warm_up(client, api_offline=False, out=print, clock=time.monotonic):
    """Warm up every configured KB and print one line each plus the offline verdict. Returns the exit code."""
    try:
        kbs = client.list_kbs() or []
    except ApiClientError as exc:
        out("Warm-up: can't list the KBs ({0}).".format(exc.message))
        return EXIT_UNREACHABLE
    if not kbs:
        out("Warm-up: the API lists no knowledge bases.")
        return EXIT_ATTENTION
    results = [warm_up_kb(client, kb, clock=clock) for kb in kbs]
    for _, line in results:
        out("  " + line)
    if not all(ok for ok, _ in results):
        out("Warm-up: something needs attention (above).")
        return EXIT_ATTENTION
    if api_offline:
        out("Offline check passed: the API runs with HF_HUB_OFFLINE=1 and loaded the embedder and the re-ranker "
            "from the local cache.")
    else:
        out("Models loaded. Offline loading was not tested (the API wasn't started by start_demo.ps1 with "
            "HF_HUB_OFFLINE=1).")
    return EXIT_OK


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--api-offline", action="store_true",
                        help="the API was started with HF_HUB_OFFLINE=1 (start_demo.ps1 passes this)")
    args = parser.parse_args(argv)
    print("Warm-up: one /search per knowledge base (no LLM call)...")
    return warm_up(ApiClient(args.api_url), api_offline=args.api_offline)


if __name__ == "__main__":
    sys.exit(main())
