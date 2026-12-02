"""GET /usage (F12): tokens, estimated cost, query count and latency, today and all time, in total and per KB.

"Today" starts at local midnight on the API's machine. A question routed to
two KBs counts fully in both KBs' rows, so the per-KB rows can add up to more
than the total; off-topic questions and questions asked while every KB was
disabled are in the total and the "unrouted" row only. Ingestion uses local
embeddings, so it costs 0 model tokens; its figures are document and chunk
counts.
"""

from operations.operations_query_log import KIND_ASK, OUTCOME_LLM_ERROR, OUTCOME_LLM_UNAVAILABLE, STEPS, utc_timestamp

ERROR_OUTCOMES = (OUTCOME_LLM_UNAVAILABLE, OUTCOME_LLM_ERROR)
INGESTION_NOTE = ("Ingestion makes no LLM calls: embeddings (bge-small) and re-ranking (cross-encoder) run "
                  "locally on the CPU, so their model token cost is 0.")
PRICE_NOTE = ("Estimated at paid-tier prices; the Gemini free tier this project uses is billed $0. "
              "Prices per 1M tokens, from the source and date shown.")


def local_midnight_utc(now_local):
    """The UTC timestamp string of the local midnight that starts now_local's day (an aware datetime)."""
    return utc_timestamp(now_local.replace(hour=0, minute=0, second=0, microsecond=0))


def totals(rows):
    """Figures for a set of query log rows (see GET /usage in SPEC.md)."""
    asks = [row for row in rows if row["kind"] == KIND_ASK]
    ask_costs = [row["estimated_cost_usd"] for row in asks if row["estimated_cost_usd"] is not None]
    latencies = [row["total_latency_ms"] for row in asks if row["total_latency_ms"] is not None]
    reranks = [row["rerank_latency_ms"] for row in asks if row["rerank_latency_ms"] is not None]
    costs = [row["estimated_cost_usd"] for row in rows if row["estimated_cost_usd"] is not None]
    return {
        "queries": len(asks),
        "judge_only_calls": len(rows) - len(asks),
        "errors": sum(1 for row in asks if row["outcome"] in ERROR_OUTCOMES),
        "input_tokens": sum(row["input_tokens"] for row in rows),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "tokens_by_step": {step: {"input_tokens": sum(row[step + "_input_tokens"] for row in rows),
                                  "output_tokens": sum(row[step + "_output_tokens"] for row in rows)}
                           for step in STEPS},
        "estimated_cost_usd": sum(costs),
        "cost_per_query_usd": (sum(ask_costs) / len(ask_costs)) if ask_costs else None,
        "average_latency_ms": (sum(latencies) / len(latencies)) if latencies else None,
        "average_rerank_latency_ms": (sum(reranks) / len(reranks)) if reranks else None,
        "unpriced_rows": sum(1 for row in rows if row["unpriced_models"]),
    }


def recent_entry(row):
    """A recent-queries line: what was asked, where it went, what it cost."""
    return {key: row[key] for key in (
        "query_id", "kind", "asked_at", "question", "kb_ids", "outcome", "input_tokens", "output_tokens",
        "rerank_latency_ms", "total_latency_ms", "estimated_cost_usd", "unpriced_models")}


def usage_report(query_log, kb_infos, enabled, ingestion_counts, prices, now_local, latest_eval=None,
                 recent_limit=20):
    """The GET /usage body.

    kb_infos: {kb_id: KbInfo} in config order; enabled: {kb_id: bool};
    ingestion_counts: {kb_id: {documents, chunks, table_chunks}} for documents in success.
    """
    since = local_midnight_utc(now_local)
    all_rows = query_log.rows()
    today_rows = [row for row in all_rows if row["asked_at"] >= since]
    per_kb = []
    for kb_id, info in kb_infos.items():
        per_kb.append({
            "kb_id": kb_id, "name": info.name, "enabled": enabled.get(kb_id, True),
            "today": totals([row for row in today_rows if kb_id in row["kb_ids"]]),
            "all_time": totals([row for row in all_rows if kb_id in row["kb_ids"]]),
        })
    ingestion = []
    for kb_id, info in kb_infos.items():
        counts = ingestion_counts.get(kb_id, {})
        ingestion.append({"kb_id": kb_id, "name": info.name, "documents": counts.get("documents", 0),
                          "chunks": counts.get("chunks", 0), "table_chunks": counts.get("table_chunks", 0),
                          "model_tokens": 0, "estimated_cost_usd": 0.0})
    return {
        "generated_at": utc_timestamp(now_local),
        "today_since": since,
        "today": totals(today_rows),
        "all_time": totals(all_rows),
        "per_kb": per_kb,
        "unrouted": {"today": totals([row for row in today_rows if row["kind"] == KIND_ASK and not row["kb_ids"]]),
                     "all_time": totals([row for row in all_rows if row["kind"] == KIND_ASK and not row["kb_ids"]])},
        "ingestion": ingestion,
        "ingestion_note": INGESTION_NOTE,
        "recent_queries": [recent_entry(row) for row in query_log.recent(recent_limit)],
        "prices": prices.as_dict(),
        "price_note": PRICE_NOTE,
        "latest_eval": latest_eval,
    }
