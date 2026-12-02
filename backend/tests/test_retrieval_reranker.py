"""F7 re-ranking: CrossEncoderReranker with a mocked model, rerank() ordering, rank_candidates() fallback.

No model download: the cross-encoder is a fake factory, the reranker in rank tests is FakeReranker.
"""

import os
import sys
import threading
import unittest

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(CURRENT_DIR), "app")
for path in (APP_DIR, CURRENT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from retrieval_fakes import FakeReranker

from retrieval.retrieval_reranker import (
    CROSS_ENCODER_MODEL_NAME,
    RERANK_FAILED_DETAILS,
    CrossEncoderReranker,
    rank_candidates,
    rerank,
)


class FakeCrossEncoder(object):
    """Records predict calls; scores a pair by passage length; fails if two calls overlap."""

    def __init__(self):
        self.calls = []
        self._busy = threading.Lock()

    def predict(self, pairs, **kwargs):
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("Already borrowed")
        try:
            self.calls.append((list(pairs), kwargs))
            return [len(text) / 10.0 for _query, text in pairs]
        finally:
            self._busy.release()


class CountingFactory(object):
    def __init__(self, delay_event=None):
        self.loads = []
        self.model = FakeCrossEncoder()
        self.delay_event = delay_event

    def __call__(self, model_name):
        if self.delay_event is not None:
            self.delay_event.wait(2)
        self.loads.append(model_name)
        return self.model


def hit(chunk_id, text):
    return {"chunk_id": chunk_id, "fused_score": 0.01, "sources": [], "text": text, "document_id": "doc",
            "original_filename": "doc.pdf", "page_start": 1, "page_end": 1, "kb_id": "hw_datasheets"}


class TestCrossEncoderReranker(unittest.TestCase):
    def test_model_name_is_the_decided_cross_encoder(self):
        self.assertEqual(CROSS_ENCODER_MODEL_NAME, "cross-encoder/ms-marco-MiniLM-L-6-v2")
        self.assertEqual(CrossEncoderReranker(model_factory=CountingFactory()).model_name, CROSS_ENCODER_MODEL_NAME)

    def test_no_load_at_construction_and_one_load_for_many_calls(self):
        factory = CountingFactory()
        reranker = CrossEncoderReranker(model_factory=factory)
        self.assertEqual(factory.loads, [])
        self.assertFalse(reranker.loaded)
        reranker.score("q", ["a"])
        reranker.score("q", ["b", "c"])
        self.assertEqual(factory.loads, [CROSS_ENCODER_MODEL_NAME])
        self.assertTrue(reranker.loaded)

    def test_scores_query_passage_pairs_as_plain_floats_in_order(self):
        factory = CountingFactory()
        reranker = CrossEncoderReranker(model_factory=factory, batch_size=8)
        scores = reranker.score("which pin?", ["ab", "abcd"])
        self.assertEqual(scores, [0.2, 0.4])
        self.assertTrue(all(type(value) is float for value in scores))
        pairs, kwargs = factory.model.calls[0]
        self.assertEqual(pairs, [("which pin?", "ab"), ("which pin?", "abcd")])
        self.assertEqual(kwargs["batch_size"], 8)
        self.assertIs(kwargs["show_progress_bar"], False)

    def test_no_texts_means_no_load_and_no_call(self):
        factory = CountingFactory()
        self.assertEqual(CrossEncoderReranker(model_factory=factory).score("q", []), [])
        self.assertEqual(factory.loads, [])

    def test_concurrent_first_calls_load_once_and_predict_one_at_a_time(self):
        release = threading.Event()
        factory = CountingFactory(delay_event=release)
        reranker = CrossEncoderReranker(model_factory=factory)
        errors = []

        def call():
            try:
                for _ in range(20):
                    reranker.score("q", ["x" * 50] * 20)
            except Exception as exc:  # pragma: no cover - only on failure
                errors.append(exc)

        threads = [threading.Thread(target=call) for _ in range(4)]
        for thread in threads:
            thread.start()
        release.set()
        for thread in threads:
            thread.join(10)
        self.assertEqual(errors, [])
        self.assertEqual(factory.loads, [CROSS_ENCODER_MODEL_NAME])
        self.assertEqual(len(factory.model.calls), 80)


class TestRerank(unittest.TestCase):
    def test_reorders_by_score_and_keeps_top_n_with_both_ranks(self):
        candidates = [hit("a", "nothing here"), hit("b", "gpio17 uart"), hit("c", "gpio17 pin uart")]
        result = rerank(FakeReranker(), "gpio17 uart pin", candidates, 2)
        self.assertEqual([h["chunk_id"] for h in result], ["c", "b"])
        self.assertEqual([h["rrf_rank"] for h in result], [3, 2])
        self.assertEqual([h["rerank_rank"] for h in result], [1, 2])
        self.assertEqual([h["rerank_score"] for h in result], [3.0, 2.0])
        self.assertEqual(result[0]["text"], "gpio17 pin uart")  # every hit field is kept

    def test_equal_scores_keep_the_rrf_order(self):
        candidates = [hit(chunk_id, "same text") for chunk_id in ("z", "a", "m")]
        result = rerank(FakeReranker(), "unrelated", candidates, 3)
        self.assertEqual([h["chunk_id"] for h in result], ["z", "a", "m"])

    def test_nan_scores_sort_last(self):
        candidates = [hit("a", "nan"), hit("b", "low"), hit("c", "high")]
        reranker = FakeReranker(scores_by_text={"nan": float("nan"), "low": -1.0, "high": 2.0})
        self.assertEqual([h["chunk_id"] for h in rerank(reranker, "q", candidates, 3)], ["c", "b", "a"])

    def test_inputs_are_not_changed(self):
        candidates = [hit("a", "gpio17")]
        rerank(FakeReranker(), "gpio17", candidates, 1)
        self.assertNotIn("rerank_score", candidates[0])
        self.assertNotIn("rrf_rank", candidates[0])

    def test_empty_candidates_make_no_call(self):
        reranker = FakeReranker()
        self.assertEqual(rerank(reranker, "q", [], 10), [])
        self.assertEqual(reranker.calls, [])

    def test_the_reranker_sees_the_query_and_every_candidate_text_in_rrf_order(self):
        reranker = FakeReranker()
        rerank(reranker, "q", [hit("a", "one"), hit("b", "two")], 1)
        self.assertEqual(reranker.calls, [("q", ["one", "two"])])

    def test_bad_top_n_and_wrong_score_count_are_value_errors(self):
        for top_n in (0, -1, 2.0, True, None):
            with self.subTest(top_n=top_n):
                with self.assertRaises(ValueError):
                    rerank(FakeReranker(), "q", [hit("a", "x")], top_n)

        class ShortReranker(FakeReranker):
            def score(self, query, texts):
                return [1.0]

        with self.assertRaises(ValueError):
            rerank(ShortReranker(), "q", [hit("a", "x"), hit("b", "y")], 2)


class TestRankCandidates(unittest.TestCase):
    CANDIDATES = [hit("a", "nothing"), hit("b", "nothing"), hit("c", "gpio17 uart")]

    def clock(self):
        ticks = iter([10.0, 10.0425])
        return lambda: next(ticks)

    def test_enabled_reranks_and_reports_what_it_did(self):
        hits, info = rank_candidates(FakeReranker(), True, "gpio17 uart", self.CANDIDATES, 2, clock=self.clock())
        self.assertEqual([h["chunk_id"] for h in hits], ["c", "a"])
        self.assertEqual(hits[0]["rrf_rank"], 3)
        self.assertEqual(hits[0]["rerank_score"], 2.0)
        self.assertEqual(info, {"enabled": True, "applied": True, "model": "fake-token-overlap", "candidates": 3,
                                "top_n": 2, "latency_ms": 42.5, "error": None})

    def test_disabled_keeps_the_rrf_top_n_and_never_calls_the_reranker(self):
        reranker = FakeReranker()
        hits, info = rank_candidates(reranker, False, "gpio17", self.CANDIDATES, 2)
        self.assertEqual([(h["chunk_id"], h["rrf_rank"], h["rerank_score"]) for h in hits],
                         [("a", 1, None), ("b", 2, None)])
        self.assertEqual(reranker.calls, [])
        self.assertEqual(info, {"enabled": False, "applied": False, "model": None, "candidates": 0, "top_n": 2,
                                "latency_ms": None, "error": None})

    def test_a_failing_reranker_falls_back_to_rrf_with_a_canonical_error(self):
        reranker = FakeReranker()
        reranker.fail_with = OSError("model not in the cache and HF_HUB_OFFLINE=1")
        with self.assertLogs("retrieval.retrieval_reranker", level="ERROR"):
            hits, info = rank_candidates(reranker, True, "gpio17", self.CANDIDATES, 2)
        self.assertEqual([(h["chunk_id"], h["rrf_rank"], h["rerank_score"]) for h in hits],
                         [("a", 1, None), ("b", 2, None)])
        self.assertTrue(info["enabled"])
        self.assertFalse(info["applied"])
        self.assertIsNone(info["latency_ms"])
        self.assertEqual(info["error"]["code"], "internal_failure")
        self.assertEqual(info["error"]["details"], RERANK_FAILED_DETAILS)
        self.assertNotIn("HF_HUB_OFFLINE", str(info["error"]))

    def test_no_candidates_is_not_applied_and_makes_no_call(self):
        reranker = FakeReranker()
        hits, info = rank_candidates(reranker, True, "q", [], 10)
        self.assertEqual(hits, [])
        self.assertFalse(info["applied"])
        self.assertEqual(reranker.calls, [])
        self.assertIsNone(info["error"])


if __name__ == "__main__":
    unittest.main()
