"""Test double for F7 re-ranking: a deterministic reranker, no model download.

FakeReranker scores a passage by how many of the query's tokens it contains,
so tests can predict the re-ranked order. It records calls and can be told to fail.
"""

import os
import sys
import threading

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from indexing.indexing_keyword_index import tokenize
from retrieval.retrieval_reranker import Reranker


class FakeReranker(Reranker):
    """Score = number of distinct query tokens in the passage, or a fixed score per passage text if given."""

    model_name = "fake-token-overlap"

    def __init__(self, scores_by_text=None):
        self.scores_by_text = scores_by_text or {}
        self.calls = []
        self.fail_with = None  # an exception instance to raise from score
        self._lock = threading.Lock()

    def score(self, query, texts):
        texts = list(texts)
        with self._lock:
            self.calls.append((query, texts))
        if self.fail_with is not None:
            raise self.fail_with
        wanted = set(tokenize(query))
        return [float(self.scores_by_text.get(text, len(wanted & set(tokenize(text))))) for text in texts]
