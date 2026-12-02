"""F7 re-ranking through /search and /ask (TestClient), with a fake reranker: no model download.

Documents go through the real upload endpoint and worker (fake embedder, in-memory Chroma). The LLM is
always a FakeLlm and route() a scripted router.
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(CURRENT_DIR), "app")
for path in (APP_DIR, CURRENT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from fastapi.testclient import TestClient

from agent_fakes import KB_INFOS, FakeLlm
from indexing_fakes import FakeEmbedder, ephemeral_vector_index
from retrieval_fakes import FakeReranker
from test_api_ask import DATASHEET_QUESTION, AskApiTestCase, scripted_router
from test_api_search import make_config, make_retrieval_config

from api.api_app import create_app
from ingestion.ingestion_status_repository import SQLiteIngestionStatusRepository
from retrieval import retrieval_merge
from retrieval.retrieval_reranker import RERANK_FAILED_DETAILS, CrossEncoderReranker

REGULATOR_MD = b"# Power\n\nThe on-board regulator steps the supply down for the core.\n"


class MarkerReranker(FakeReranker):
    """Puts any chunk mentioning the regulator first, whatever RRF thought."""

    def score(self, query, texts):
        texts = list(texts)
        super().score(query, texts)
        return [1.0 if "regulator" in text.lower() else 0.0 for text in texts]


class RerankApiTestCase(AskApiTestCase):
    rerank_enabled = True

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.status_repository = SQLiteIngestionStatusRepository(os.path.join(directory.name, "api.sqlite3"))
        self.embedder = FakeEmbedder()
        self.llm = FakeLlm("route reply", "GPIO17 doubles as a UART pin [2].")
        self.reranker = MarkerReranker()
        self.app = create_app(
            config=make_config(), status_repository=self.status_repository,
            upload_dir=os.path.join(directory.name, "uploads"), embedder=self.embedder,
            vector_index=ephemeral_vector_index(self),
            retrieval_config=make_retrieval_config(rerank_enabled=self.rerank_enabled),
            llm=self.llm, kb_infos=KB_INFOS, reranker=self.reranker,
        )

    def ingest_datasheets(self, client):
        """gpio.md (matches the question's words) and regulator.md (doesn't) in hw_datasheets."""
        self.ingest(client, "hw_datasheets", "gpio.md", b"# GPIO\n\nGPIO17 doubles as a UART pin.\n")
        self.ingest(client, "hw_datasheets", "regulator.md", REGULATOR_MD)

    def ask_datasheets(self, question=DATASHEET_QUESTION, router=None):
        with TestClient(self.app) as client:
            self.ingest_datasheets(client)
            with patch("agent.agent_router.route", side_effect=router or scripted_router(["hw_datasheets"])):
                response = client.post("/ask", json={"question": question})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()


class TestAskReranked(RerankApiTestCase):
    def test_sources_follow_the_reranked_order_and_carry_both_ranks(self):
        merge_calls = []
        real_merge = retrieval_merge.merge_ranked_lists

        def spy(ranked_lists, k=60, top_n=10):
            merge_calls.append(top_n)
            return real_merge(ranked_lists, k=k, top_n=top_n)

        with patch("retrieval.retrieval_merge.merge_ranked_lists", side_effect=spy):
            body = self.ask_datasheets()
        self.assertEqual(merge_calls, [20])  # RRF keeps RERANK_CANDIDATES for the cross-encoder
        first, second = body["sources"][:2]
        self.assertEqual((first["number"], first["document"]), (1, "regulator.md"))
        self.assertEqual(first["rerank_score"], 1.0)
        self.assertGreater(first["rrf_rank"], 1)  # RRF had it lower: only the vector list found it
        self.assertEqual((second["document"], second["rrf_rank"], second["rerank_score"]), ("gpio.md", 1, 0.0))
        self.assertTrue(second["cited"])

        prompt = self.llm.calls[1][0]
        self.assertLess(prompt.index("[1] (document: regulator.md"), prompt.index("[2] (document: gpio.md"))
        query, texts = self.reranker.calls[0]
        self.assertEqual(query, DATASHEET_QUESTION)
        self.assertIn("GPIO17", texts[0])  # the cross-encoder gets the candidates in RRF order
        rerank = body["rerank"]
        self.assertEqual({key: rerank[key] for key in ("enabled", "applied", "model", "top_n", "error")},
                         {"enabled": True, "applied": True, "model": "fake-token-overlap", "top_n": 10,
                          "error": None})
        self.assertEqual(rerank["candidates"], len(texts))
        self.assertGreaterEqual(rerank["latency_ms"], 0.0)

    def test_a_failing_reranker_still_answers_in_rrf_order(self):
        self.reranker.fail_with = RuntimeError("boom")
        with self.assertLogs("retrieval.retrieval_reranker", level="ERROR"):
            body = self.ask_datasheets()
        self.assertEqual(body["answer"], "GPIO17 doubles as a UART pin [2].")
        self.assertEqual([s["rrf_rank"] for s in body["sources"]], [s["number"] for s in body["sources"]])
        self.assertTrue(all(s["rerank_score"] is None for s in body["sources"]))
        self.assertEqual(body["sources"][0]["document"], "gpio.md")
        self.assertFalse(body["rerank"]["applied"])
        self.assertEqual(body["rerank"]["error"]["code"], "internal_failure")
        self.assertEqual(body["rerank"]["error"]["details"], RERANK_FAILED_DETAILS)

    def test_off_topic_question_is_not_reranked(self):
        with TestClient(self.app) as client:
            with patch("agent.agent_router.route", side_effect=scripted_router([])):
                body = client.post("/ask", json={"question": "Who won the 1998 World Cup?"}).json()
        self.assertTrue(body["off_topic"])
        self.assertEqual(self.reranker.calls, [])
        self.assertTrue(body["rerank"]["enabled"])
        self.assertFalse(body["rerank"]["applied"])


class TestAskRerankDisabled(RerankApiTestCase):
    rerank_enabled = False

    def test_sources_are_the_rrf_top_10_without_scores(self):
        body = self.ask_datasheets()
        self.assertEqual(self.reranker.calls, [])
        self.assertEqual(body["sources"][0]["document"], "gpio.md")
        self.assertEqual([s["rrf_rank"] for s in body["sources"]], [s["number"] for s in body["sources"]])
        self.assertTrue(all(s["rerank_score"] is None for s in body["sources"]))
        self.assertEqual(body["rerank"], {"enabled": False, "applied": False, "model": None, "candidates": 0,
                                          "top_n": 10, "latency_ms": None, "error": None})


class TestSearchReranked(RerankApiTestCase):
    def search(self, body, ingest=True):
        with TestClient(self.app) as client:
            if ingest:
                self.ingest_datasheets(client)
            response = client.post("/search", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_returns_the_rrf_order_and_the_reranked_order_with_scores(self):
        body = self.search({"query": DATASHEET_QUESTION, "kb_ids": ["hw_datasheets"], "top_n": 1})
        merged, reranked = body["merged"], body["reranked"]
        self.assertEqual(merged[0]["original_filename"], "gpio.md")  # RRF order, unchanged shape
        self.assertNotIn("rerank_score", merged[0])
        self.assertEqual(len(merged), 2)  # every candidate (up to 20) shows, not just top_n
        self.assertEqual(len(reranked), 1)
        top = reranked[0]
        self.assertEqual(top["original_filename"], "regulator.md")
        self.assertEqual((top["rerank_rank"], top["rerank_score"]), (1, 1.0))
        self.assertEqual(top["chunk_id"], merged[top["rrf_rank"] - 1]["chunk_id"])
        self.assertTrue(body["rerank"]["applied"])
        self.assertEqual(body["rerank"]["candidates"], 2)

    def test_request_can_switch_reranking_off(self):
        body = self.search({"query": DATASHEET_QUESTION, "kb_ids": ["hw_datasheets"], "rerank": False})
        self.assertIsNone(body["reranked"])
        self.assertFalse(body["rerank"]["enabled"])
        self.assertEqual(self.reranker.calls, [])
        self.assertEqual(body["merged"][0]["original_filename"], "gpio.md")

    def test_rrf_keeps_max_of_top_n_and_candidates(self):
        calls = []

        def fake_merge(ranked_lists, k=60, top_n=10):
            calls.append(top_n)
            return []

        with patch("retrieval.retrieval_merge.merge_ranked_lists", side_effect=fake_merge):
            for top_n in (5, 30):
                self.search({"query": "gpio", "top_n": top_n}, ingest=False)
            self.search({"query": "gpio", "top_n": 5, "rerank": False}, ingest=False)
        self.assertEqual(calls, [20, 30, 5])

    def test_merge_error_means_no_reranked_list(self):
        with patch("retrieval.retrieval_merge.merge_ranked_lists", side_effect=NotImplementedError()):
            body = self.search({"query": "gpio17"}, ingest=False)
        self.assertIsNone(body["merged"])
        self.assertIsNone(body["reranked"])
        self.assertFalse(body["rerank"]["applied"])
        self.assertEqual(self.reranker.calls, [])

    def test_failing_reranker_keeps_the_rrf_list_and_reports_the_error(self):
        self.reranker.fail_with = RuntimeError("boom")
        with self.assertLogs("retrieval.retrieval_reranker", level="ERROR"):
            body = self.search({"query": DATASHEET_QUESTION, "kb_ids": ["hw_datasheets"]})
        self.assertTrue(body["merged"])
        self.assertIsNone(body["reranked"])
        self.assertEqual(body["rerank"]["error"]["code"], "internal_failure")


class TestSearchRerankOverride(RerankApiTestCase):
    rerank_enabled = False

    def test_request_can_switch_reranking_on(self):
        with TestClient(self.app) as client:
            self.ingest_datasheets(client)
            body = client.post("/search", json={"query": DATASHEET_QUESTION, "rerank": True}).json()
        self.assertEqual(body["reranked"][0]["original_filename"], "regulator.md")
        self.assertTrue(body["rerank"]["applied"])


class TestDefaultReranker(unittest.TestCase):
    def test_default_is_the_cross_encoder_and_it_is_not_loaded_at_startup(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        app = create_app(
            config=make_config(),
            status_repository=SQLiteIngestionStatusRepository(os.path.join(directory.name, "api.sqlite3")),
            upload_dir=os.path.join(directory.name, "uploads"), embedder=FakeEmbedder(),
            vector_index=ephemeral_vector_index(self), llm=FakeLlm(), kb_infos=KB_INFOS,
        )
        with TestClient(app) as client:
            self.assertEqual(client.get("/kbs").status_code, 200)
        self.assertIsInstance(app.state.reranker, CrossEncoderReranker)
        self.assertFalse(app.state.reranker.loaded)


if __name__ == "__main__":
    unittest.main()
