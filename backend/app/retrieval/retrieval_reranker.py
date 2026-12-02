"""Re-ranking of the RRF candidates with a cross-encoder (F7).

RRF (retrieval_merge.py) fuses the vector and keyword lists by rank only: a
chunk found by one list alone ranks low even when it is the best match. A
cross-encoder reads the question and one chunk together and scores how well
the chunk answers it. /ask and /search take the RRF top RERANK_CANDIDATES (20),
score each candidate, and keep the best 10.

Model: cross-encoder/ms-marco-MiniLM-L-6-v2 on CPU (decided 2026-12-01). It
loads lazily on first use, once per process, like the embedder; once it is in
the Hugging Face cache it loads with HF_HUB_OFFLINE=1. Tests inject a fake
model factory or a fake Reranker and never download it.
"""

import logging
import math
import threading
import time
from abc import ABC, abstractmethod

from ingestion.ingestion_error_model import ERROR_INTERNAL_FAILURE, build_ingestion_error

LOGGER = logging.getLogger(__name__)

# A code constant, like the embedding model: changing it changes every ranking, so it goes through a decision.
CROSS_ENCODER_MODEL_NAME = "cross-encoder/ms-marco-MiniLM-L-6-v2"
DEFAULT_PREDICT_BATCH_SIZE = 32
RERANK_FAILED_DETAILS = "Re-ranking failed, so the sources are in RRF order"


class Reranker(ABC):
    """Scores passages against a query; a higher score means more relevant."""

    model_name = None

    @abstractmethod
    def score(self, query, texts):
        """Return one float per text, in order."""


def _load_cross_encoder(model_name):
    # Imported here so torch only loads when the model is first needed.
    from sentence_transformers import CrossEncoder

    return CrossEncoder(model_name, device="cpu")


class CrossEncoderReranker(Reranker):
    """cross-encoder/ms-marco-MiniLM-L-6-v2 on CPU through sentence-transformers.

    One instance is shared by the API threads. The model is loaded once behind a
    lock, and predict calls are serialized (Hugging Face fast tokenizers raise
    "Already borrowed" when used concurrently). The scores are the model's raw
    relevance values: only their order matters, not their scale.
    """

    model_name = CROSS_ENCODER_MODEL_NAME

    def __init__(self, model_factory=None, batch_size=DEFAULT_PREDICT_BATCH_SIZE):
        self._model_factory = model_factory if model_factory is not None else _load_cross_encoder
        self._batch_size = batch_size
        self._model = None
        self._load_lock = threading.Lock()
        self._predict_lock = threading.Lock()

    @property
    def loaded(self):
        return self._model is not None

    def _get_model(self):
        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    self._model = self._model_factory(self.model_name)
        return self._model

    def score(self, query, texts):
        texts = list(texts)
        if not texts:
            return []
        model = self._get_model()
        with self._predict_lock:
            scores = model.predict([(query, text) for text in texts], batch_size=self._batch_size,
                                   show_progress_bar=False, convert_to_numpy=True)
        return [float(value) for value in scores]


def _sort_key(scored):
    score = scored["rerank_score"]
    # A NaN score (never seen) sorts last instead of breaking the order.
    return (math.isnan(score), -score if not math.isnan(score) else 0.0, scored["rrf_rank"])


def rerank(reranker, query, candidates, top_n):
    """Re-order RRF candidates by cross-encoder score and keep the best top_n.

    candidates is the merged list in RRF order (best first). Returns new dicts
    (the inputs are not changed) with three more keys: rrf_rank (1-based
    position in candidates), rerank_score and rerank_rank (1-based position in
    the result). Sorted by rerank_score, highest first; equal scores keep their
    RRF order. A reranker returning the wrong number of scores is a ValueError.
    """
    if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n <= 0:
        raise ValueError("top_n must be a positive integer, got {0!r}".format(top_n))
    candidates = list(candidates)
    if not candidates:
        return []
    scores = reranker.score(query, [hit["text"] for hit in candidates])
    if len(scores) != len(candidates):
        raise ValueError("reranker returned {0} scores for {1} candidates".format(len(scores), len(candidates)))
    scored = [dict(hit, rrf_rank=position, rerank_score=float(value))
              for position, (hit, value) in enumerate(zip(candidates, scores), start=1)]
    scored.sort(key=_sort_key)
    result = scored[:top_n]
    for position, hit in enumerate(result, start=1):
        hit["rerank_rank"] = position
    return result


def rank_candidates(reranker, enabled, query, merged, top_n, clock=time.perf_counter):
    """The hits the answer step sees, and what re-ranking did: (hits, info).

    With enabled and a reranker: the merged RRF candidates re-ranked, best top_n.
    Otherwise, or if the reranker fails (logged, never raised): the RRF top_n.
    Every hit gets rrf_rank, and rerank_score (null without re-ranking).

    info: {enabled, applied, model, candidates, top_n, latency_ms, error}; error
    is the canonical error body when re-ranking failed, else null. latency_ms is
    the scoring time (the first call also pays the model load).
    """
    merged = list(merged)
    info = {"enabled": bool(enabled), "applied": False,
            "model": getattr(reranker, "model_name", None) if enabled else None,
            "candidates": len(merged) if enabled else 0, "top_n": top_n, "latency_ms": None, "error": None}
    if enabled and reranker is not None and merged:
        started = clock()
        try:
            hits = rerank(reranker, query, merged, top_n)
        except Exception:
            LOGGER.exception("Re-ranking failed; using the RRF order")
            info["error"] = build_ingestion_error(ERROR_INTERNAL_FAILURE, details=RERANK_FAILED_DETAILS)
        else:
            info.update(applied=True, latency_ms=round((clock() - started) * 1000.0, 1))
            return hits, info
    hits = [dict(hit, rrf_rank=position, rerank_score=None) for position, hit in enumerate(merged[:top_n], start=1)]
    return hits, info
