"""warm_up: one free /search per enabled KB, the per-KB verdicts, the offline verdict and the exit codes.
The API client is a fake: no LLM, no network."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import warm_up
from demo_common import ApiClientError

RERANK_OK = {"enabled": True, "applied": True, "model": "cross-encoder/ms-marco-MiniLM-L-6-v2",
             "latency_ms": 812.0, "error": None}


def kb(kb_id, enabled=True, success=3):
    return {"kb_id": kb_id, "name": kb_id.upper(), "description": "about " + kb_id, "enabled": enabled,
            "counts": {"queued": 0, "processing": 0, "success": success, "failed": 0}}


def search_body(kb_id, vector=2, keyword=1, rerank=None):
    return {"results": {kb_id: {"vector": [{"chunk_id": "v"}] * vector, "keyword": [{"chunk_id": "k"}] * keyword}},
            "rerank": dict(RERANK_OK) if rerank is None else rerank}


class FakeClient:
    def __init__(self, kbs, bodies=None, kbs_error=None):
        self.kbs, self.bodies, self.kbs_error = kbs, bodies or {}, kbs_error
        self.searches = []

    def list_kbs(self):
        if self.kbs_error:
            raise self.kbs_error
        return self.kbs

    def search(self, query, kb_ids=None, top_n=None, rerank=None):
        self.searches.append({"query": query, "kb_ids": kb_ids, "top_n": top_n, "rerank": rerank})
        body = self.bodies.get(kb_ids[0])
        if isinstance(body, Exception):
            raise body
        return body if body is not None else search_body(kb_ids[0])


def run(client, **kwargs):
    lines = []
    code = warm_up.warm_up(client, out=lines.append, clock=iter(range(100)).__next__, **kwargs)
    return code, "\n".join(lines)


class WarmUpTest(unittest.TestCase):
    def test_one_search_per_kb_with_its_description_and_no_rerank_override(self):
        client = FakeClient([kb("it"), kb("hw")])
        code, text = run(client, api_offline=True)
        self.assertEqual(warm_up.EXIT_OK, code)
        self.assertEqual([["it"], ["hw"]], [s["kb_ids"] for s in client.searches])
        self.assertEqual(["about it", "about hw"], [s["query"] for s in client.searches])
        self.assertTrue(all(s["rerank"] is None and s["top_n"] == warm_up.TOP_N for s in client.searches))
        self.assertIn("it: OK, 2 vector + 1 keyword hits", text)
        self.assertIn("812 ms", text)
        self.assertIn("Offline check passed", text)

    def test_without_the_offline_flag_it_says_offline_was_not_tested(self):
        code, text = run(FakeClient([kb("it")]))
        self.assertEqual(warm_up.EXIT_OK, code)
        self.assertNotIn("Offline check passed", text)
        self.assertIn("Offline loading was not tested", text)

    def test_a_rerank_failure_needs_attention_and_never_claims_offline_works(self):
        failed = {"enabled": True, "applied": False, "model": "m", "latency_ms": None,
                  "error": {"code": "internal_failure", "message": "x", "details": "model not in cache"}}
        code, text = run(FakeClient([kb("it")], {"it": search_body("it", rerank=failed)}), api_offline=True)
        self.assertEqual(warm_up.EXIT_ATTENTION, code)
        self.assertIn("re-ranking FAILED (model not in cache)", text)
        self.assertNotIn("Offline check passed", text)

    def test_rerank_switched_off_needs_attention(self):
        off = {"enabled": False, "applied": False, "model": "m", "latency_ms": None, "error": None}
        code, text = run(FakeClient([kb("it")], {"it": search_body("it", rerank=off)}))
        self.assertEqual(warm_up.EXIT_ATTENTION, code)
        self.assertIn("re-ranking is OFF", text)

    def test_no_vector_hits_needs_attention(self):
        code, text = run(FakeClient([kb("it")], {"it": search_body("it", vector=0)}))
        self.assertEqual(warm_up.EXIT_ATTENTION, code)
        self.assertIn("no vector hits", text)

    def test_a_search_error_is_reported_and_the_other_kbs_still_run(self):
        error = ApiClientError("api", "The API failed.", code="internal_failure", status_code=500)
        client = FakeClient([kb("it"), kb("hw")], {"it": error})
        code, text = run(client, api_offline=True)
        self.assertEqual(warm_up.EXIT_ATTENTION, code)
        self.assertIn("it: /search FAILED (The API failed.)", text)
        self.assertIn("hw: OK", text)
        self.assertEqual(2, len(client.searches))

    def test_disabled_and_empty_kbs_are_not_searched(self):
        client = FakeClient([kb("it", enabled=False), kb("hw", success=0)])
        code, text = run(client)
        self.assertEqual(warm_up.EXIT_ATTENTION, code)
        self.assertEqual([], client.searches)
        self.assertIn("it: DISABLED", text)
        self.assertIn("hw: no processed documents", text)

    def test_unreachable_api_and_no_kbs(self):
        down = ApiClientError("connection", "Can't reach the API at http://x.")
        self.assertEqual(warm_up.EXIT_UNREACHABLE, run(FakeClient([], kbs_error=down))[0])
        self.assertEqual(warm_up.EXIT_ATTENTION, run(FakeClient([]))[0])


if __name__ == "__main__":
    unittest.main()
