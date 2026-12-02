"""Retrieval settings from the environment (F3, F7).

Kept apart from IngestionConfig. Importing the ingestion config module loads
the repo-root .env, so RETRIEVAL_* and RERANK_* values set there apply here too.
"""

import logging
import os

import ingestion.ingestion_config_manager  # noqa: F401  (loads the repo-root .env)

LOGGER = logging.getLogger(__name__)

# Hits per ranked list (vector and keyword), per KB.
DEFAULT_RETRIEVAL_TOP_K = 20
# F7: re-rank the RRF results with the cross-encoder, and how many RRF results it scores.
DEFAULT_RERANK_ENABLED = True
DEFAULT_RERANK_CANDIDATES = 20
MAX_RERANK_CANDIDATES = 100
TRUE_WORDS = ("1", "true", "yes", "on")
FALSE_WORDS = ("0", "false", "no", "off")


def _resolve_positive_int(name, raw_value, default, maximum=None):
    """A positive integer (at most maximum), or the default with a warning for a typo (empty means default)."""
    if raw_value is None or not raw_value.strip():
        return default
    try:
        value = int(raw_value)
    except ValueError:
        value = 0
    if value <= 0 or (maximum is not None and value > maximum):
        LOGGER.warning("%s=%r is invalid; using %d", name, raw_value, default)
        return default
    return value


def _resolve_top_k(raw_value):
    return _resolve_positive_int("RETRIEVAL_TOP_K", raw_value, DEFAULT_RETRIEVAL_TOP_K)


def _resolve_bool(name, raw_value, default):
    """true/false, 1/0, yes/no, on/off (any case); empty means default; anything else warns and uses default."""
    if raw_value is None or not raw_value.strip():
        return default
    word = raw_value.strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    LOGGER.warning("%s=%r is invalid; using %s", name, raw_value, "true" if default else "false")
    return default


class RetrievalConfig(object):
    """
    Environment variables:
      - RETRIEVAL_TOP_K: hits per ranked list (default 20)
      - RERANK_ENABLED: re-rank the RRF results with the cross-encoder (default true; F7)
      - RERANK_CANDIDATES: RRF results the cross-encoder scores, 1-100 (default 20; F7)
    """

    def __init__(self):
        self.top_k = _resolve_top_k(os.getenv("RETRIEVAL_TOP_K", ""))
        self.rerank_enabled = _resolve_bool("RERANK_ENABLED", os.getenv("RERANK_ENABLED", ""),
                                            DEFAULT_RERANK_ENABLED)
        self.rerank_candidates = _resolve_positive_int("RERANK_CANDIDATES", os.getenv("RERANK_CANDIDATES", ""),
                                                       DEFAULT_RERANK_CANDIDATES, MAX_RERANK_CANDIDATES)

    def as_dict(self):
        return {"top_k": self.top_k, "rerank_enabled": self.rerank_enabled,
                "rerank_candidates": self.rerank_candidates}
