"""A fake API client and sample API responses for the UI tests (no network)."""

import os
import sys

UI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if UI_DIR not in sys.path:
    sys.path.insert(0, UI_DIR)

KBS = [
    {"kb_id": "it_policies", "name": "IT policies", "description": "University IT policies and procedures.",
     "enabled": True, "counts": {"queued": 0, "processing": 0, "success": 3, "failed": 1}, "total": 4},
    {"kb_id": "hw_datasheets", "name": "Hardware datasheets", "description": "Public hardware datasheets.",
     "enabled": True, "counts": {"queued": 1, "processing": 0, "success": 4, "failed": 0}, "total": 5},
]


def document(name, status, failure_code=None, failure_reason=None, kb_id="it_policies", strategy=None,
             provenance=None):
    """A GET /documents entry. strategy: a dict of the F8/F9 fields for a processed document, else all null.

    provenance: the F13 fields (source_url, ingested_at, age_days, stale), else all null.
    """
    terminal = status in ("success", "failed")
    result = {
        "document_id": "doc-" + name, "kb_id": kb_id, "original_filename": name, "file_type": ".pdf",
        "file_size_bytes": 100, "ingestion_status": status, "upload_timestamp": "2026-10-22T10:00:00Z",
        "queued_at": "2026-10-22T10:00:00Z", "processing_at": None, "completed_at": None,
        "updated_at": "2026-10-22T10:00:05Z", "failure_reason": failure_reason, "failure_code": failure_code,
        "is_terminal": terminal, "should_poll": not terminal,
        "chunking_strategy": None, "recommended_strategy": None, "recommendation_reason": None,
        "structure": None, "chunk_count": None, "table_chunk_count": None,
        "source_url": None, "ingested_at": None, "age_days": None, "stale": None,
    }
    result.update(strategy or {})
    result.update(provenance or {})
    return result


def strategy(applied="table_aware", recommended="table_aware", reason="1 table holds 32% of the text.",
             tables=1, share=0.317, chunks=6, table_chunks=2):
    """The F8/F9 fields GET /documents adds to a processed document."""
    return {
        "chunking_strategy": applied, "recommended_strategy": recommended, "recommendation_reason": reason,
        "structure": {"page_count": 2, "table_count": tables, "table_char_share": share,
                      "heading_density": 27.9, "avg_line_length": 58.3},
        "chunk_count": chunks, "table_chunk_count": table_chunks,
    }


def ask_result(**overrides):
    result = {
        "question": "What are the board dimensions of the Pico?",
        "answer": "The board is 51 × 21 mm [2].",
        "no_answer": False,
        "off_topic": False,
        "sources": [
            {"number": 1, "chunk_id": "c1", "document_id": "d1", "document": "pico-datasheet.pdf",
             "page_start": 4, "page_end": 4, "kb_id": "hw_datasheets", "snippet": "GPIO overview", "cited": False},
            {"number": 2, "chunk_id": "c2", "document_id": "d1", "document": "pico-datasheet.pdf",
             "page_start": 6, "page_end": 7, "kb_id": "hw_datasheets", "snippet": "51 × 21 mm PCB", "cited": True},
        ],
        "kb_ids": ["hw_datasheets"],
        "route_reason": "Board dimensions are in hardware datasheets.",
        "routing_fallback": False,
        "query_id": 7,
        "usage": {"input_tokens": 3593, "output_tokens": 56, "calls": [
            {"step": "route", "model": "gemini-3.5-flash-lite", "input_tokens": 363, "output_tokens": 28},
            {"step": "answer", "model": "gemini-3.5-flash-lite", "input_tokens": 3230, "output_tokens": 28},
        ]},
    }
    result.update(overrides)
    return result


def judge_result(**overrides):
    result = {
        "faithfulness": 5, "answer_relevancy": 4, "unsupported_claims": [],
        "reason": "Every claim is in source [2]; it answers the size but not the weight.",
        "judge_error": None, "attempts": 1, "judged_chunk_ids": ["c2"], "missing_chunk_ids": [],
        "usage": {"input_tokens": 900, "output_tokens": 60, "calls": [
            {"step": "judge", "model": "gemini-3.5-flash-lite", "input_tokens": 900, "output_tokens": 60}]},
    }
    result.update(overrides)
    return result


def figures(queries=0, input_tokens=0, output_tokens=0, cost=0.0, per_query=None, latency=None, judge_only=0,
            errors=0, unpriced=0):
    """One period's figures from GET /usage (F12)."""
    return {
        "queries": queries, "judge_only_calls": judge_only, "errors": errors, "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "tokens_by_step": {"route": {"input_tokens": 300, "output_tokens": 20},
                           "answer": {"input_tokens": input_tokens - 300 if input_tokens else 0, "output_tokens": 30},
                           "judge": {"input_tokens": 0, "output_tokens": 0}},
        "estimated_cost_usd": cost, "cost_per_query_usd": per_query, "average_latency_ms": latency,
        "average_rerank_latency_ms": None, "unpriced_rows": unpriced,
    }


def usage_result(latest_eval="default", today=None, all_time=None, recent=None):
    """A GET /usage body (F12)."""
    if latest_eval == "default":
        latest_eval = {"source": "eval_run", "file": "eval_20261201_215050.json", "label": "RERANK-ON",
                       "commit": "507ec43", "run_at": "2026-12-01 21:50", "questions": 15, "routing_accuracy": 1.0,
                       "hit_at_5": 0.857, "context_recall": 0.89, "faithfulness": 5.0, "answer_relevancy": 5.0,
                       "judged": True, "passed": 13, "ask_tokens_per_question": 3016,
                       "estimated_cost_per_question_usd": 0.00151, "priced_questions": 15}
    today = today if today is not None else figures(2, 7000, 100, 0.0024, 0.0012, 2400.0)
    all_time = all_time if all_time is not None else figures(5, 17000, 260, 0.0058, 0.00116, 2100.0, judge_only=1)
    return {
        "generated_at": "2026-12-04T16:00:00Z", "today_since": "2026-12-04T06:00:00Z",
        "today": today, "all_time": all_time,
        "per_kb": [
            {"kb_id": "it_policies", "name": "IT policies", "enabled": True,
             "today": figures(1, 3500, 50, 0.0012, 0.0012, 2000.0), "all_time": figures(3, 10000, 150, 0.0035)},
            {"kb_id": "hw_datasheets", "name": "Hardware datasheets", "enabled": False,
             "today": figures(1, 3500, 50, 0.0012, 0.0012, 2800.0), "all_time": figures(2, 7000, 110, 0.0023)},
        ],
        "unrouted": {"today": figures(), "all_time": figures(1, 350, 20, 0.0001, 0.0001, 900.0)},
        "ingestion": [
            {"kb_id": "it_policies", "name": "IT policies", "documents": 3, "chunks": 120, "table_chunks": 9,
             "model_tokens": 0, "estimated_cost_usd": 0.0},
            {"kb_id": "hw_datasheets", "name": "Hardware datasheets", "documents": 4, "chunks": 87,
             "table_chunks": 9, "model_tokens": 0, "estimated_cost_usd": 0.0},
        ],
        "ingestion_note": "Ingestion makes no LLM calls: embeddings and re-ranking run locally.",
        "recent_queries": recent if recent is not None else [
            {"query_id": 5, "kind": "ask", "asked_at": "2026-12-04T15:59:00Z", "question": "Flash on the Pico?",
             "kb_ids": ["hw_datasheets"], "outcome": "answered", "input_tokens": 3500, "output_tokens": 50,
             "rerank_latency_ms": 1000.0, "total_latency_ms": 2800.0, "estimated_cost_usd": 0.0012,
             "unpriced_models": []},
        ],
        "prices": {"source": "https://aistudio.google.com/docs/pricing", "checked_on": "2026-12-01",
                   "tier": "Paid tier",
                   "models": {"gemini-3.5-flash-lite": {"input_usd_per_million": 0.3, "output_usd_per_million": 2.5}}},
        "price_note": "Estimated at paid-tier prices; the Gemini free tier this project uses is billed $0.",
        "latest_eval": latest_eval,
    }


class FakeClient:
    """Answers like ApiClient. errors maps a method name to the ApiClientError it raises."""

    def __init__(self, kbs=None, documents=None, upload_response=None, ask_response=None, errors=None,
                 judge_response=None, usage_response=None):
        self.kbs = [dict(kb) for kb in (KBS if kbs is None else kbs)]
        self.usage_response = usage_response
        self.documents = [] if documents is None else documents
        self.upload_response = upload_response
        self.ask_response = ask_response
        self.judge_response = judge_response
        self.errors = errors or {}
        self.calls = []

    def _call(self, name, *args):
        self.calls.append((name,) + args)
        if name in self.errors:
            raise self.errors[name]

    def list_kbs(self):
        self._call("list_kbs")
        return self.kbs

    def list_documents(self, kb_id=None):
        """documents is one list for every KB, or a dict of lists by kb_id."""
        self._call("list_documents", kb_id)
        if isinstance(self.documents, dict):
            return self.documents.get(kb_id, [])
        return self.documents

    def upload(self, kb_id, files):
        self._call("upload", kb_id, files)
        return self.upload_response

    def delete_document(self, kb_id, document_id):
        self._call("delete_document", kb_id, document_id)
        self.documents = [d for d in self.documents if d["document_id"] != document_id]
        return {"document_id": document_id, "kb_id": kb_id, "deleted": True}

    def ask(self, question):
        self._call("ask", question)
        return self.ask_response

    def evaluate_answer(self, question, answer, sources, expected_answer=None, query_id=None):
        self._call("evaluate_answer", question, answer, [source["chunk_id"] for source in sources], query_id)
        return self.judge_response

    def set_kb_enabled(self, kb_id, enabled):
        self._call("set_kb_enabled", kb_id, enabled)
        for kb in self.kbs:
            if kb["kb_id"] == kb_id:
                kb["enabled"] = enabled
                return kb
        return None

    def usage(self):
        self._call("usage")
        return self.usage_response
