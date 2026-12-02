"""A fake API client and sample API responses for the UI tests (no network)."""

import os
import sys

UI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if UI_DIR not in sys.path:
    sys.path.insert(0, UI_DIR)

KBS = [
    {"kb_id": "it_policies", "name": "IT policies", "description": "University IT policies and procedures.",
     "counts": {"queued": 0, "processing": 0, "success": 3, "failed": 1}, "total": 4},
    {"kb_id": "hw_datasheets", "name": "Hardware datasheets", "description": "Public hardware datasheets.",
     "counts": {"queued": 1, "processing": 0, "success": 4, "failed": 0}, "total": 5},
]


def document(name, status, failure_code=None, failure_reason=None, kb_id="it_policies", strategy=None):
    """A GET /documents entry. strategy: a dict of the F8/F9 fields for a processed document, else all null."""
    terminal = status in ("success", "failed")
    result = {
        "document_id": "doc-" + name, "kb_id": kb_id, "original_filename": name, "file_type": ".pdf",
        "file_size_bytes": 100, "ingestion_status": status, "upload_timestamp": "2026-10-22T10:00:00Z",
        "queued_at": "2026-10-22T10:00:00Z", "processing_at": None, "completed_at": None,
        "updated_at": "2026-10-22T10:00:05Z", "failure_reason": failure_reason, "failure_code": failure_code,
        "is_terminal": terminal, "should_poll": not terminal,
        "chunking_strategy": None, "recommended_strategy": None, "recommendation_reason": None,
        "structure": None, "chunk_count": None, "table_chunk_count": None,
    }
    result.update(strategy or {})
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


class FakeClient:
    """Answers like ApiClient. errors maps a method name to the ApiClientError it raises."""

    def __init__(self, kbs=None, documents=None, upload_response=None, ask_response=None, errors=None,
                 judge_response=None):
        self.kbs = KBS if kbs is None else kbs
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
        self._call("list_documents", kb_id)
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

    def evaluate_answer(self, question, answer, sources, expected_answer=None):
        self._call("evaluate_answer", question, answer, [source["chunk_id"] for source in sources])
        return self.judge_response
