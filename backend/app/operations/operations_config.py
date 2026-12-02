"""Operations settings (F12, F13): freshness threshold, model prices file and the files usage reads.

Importing the ingestion config module loads the repo-root .env, so
FRESHNESS_STALE_DAYS and MODEL_PRICES_PATH can be set there.
"""

import logging
import os

from ingestion.ingestion_config_manager import REPO_ROOT

LOGGER = logging.getLogger(__name__)

# A document ingested more than this many days ago is flagged stale (F13).
DEFAULT_FRESHNESS_STALE_DAYS = 180
# Per-model token prices with their source and date (F12). Committed, so every machine estimates the same.
DEFAULT_MODEL_PRICES_PATH = os.path.join(REPO_ROOT, "config", "model_prices.json")
# Source URLs per corpus file (F13).
DEFAULT_MANIFEST_PATH = os.path.join(REPO_ROOT, "data", "corpus", "MANIFEST.md")
# Where the latest eval quality numbers come from (shown beside the cost per query).
DEFAULT_EVAL_RUNS_DIR = os.path.join(REPO_ROOT, "data", "eval", "runs")
DEFAULT_EVAL_SET_PATH = os.path.join(REPO_ROOT, "data", "eval", "eval_set.jsonl")
DEFAULT_PROGRESS_PATH = os.path.join(REPO_ROOT, "docs", "PROGRESS.md")


def _resolve_stale_days(raw_value):
    """A positive integer, or the default with a warning for a typo (empty means default, silently)."""
    if raw_value is None or not raw_value.strip():
        return DEFAULT_FRESHNESS_STALE_DAYS
    try:
        value = int(raw_value)
    except ValueError:
        value = 0
    if value <= 0:
        LOGGER.warning("FRESHNESS_STALE_DAYS=%r is invalid; using %d", raw_value, DEFAULT_FRESHNESS_STALE_DAYS)
        return DEFAULT_FRESHNESS_STALE_DAYS
    return value


class OperationsConfig(object):
    """
    Environment variables:
      - FRESHNESS_STALE_DAYS: days after ingestion when a document is flagged stale (default 180)
      - MODEL_PRICES_PATH: per-model token prices JSON (default config/model_prices.json)

    The MANIFEST, eval-run, eval-set and PROGRESS paths are code defaults; tests set the attributes.
    """

    def __init__(self):
        self.stale_days = _resolve_stale_days(os.getenv("FRESHNESS_STALE_DAYS", ""))
        self.model_prices_path = os.getenv("MODEL_PRICES_PATH", "").strip() or DEFAULT_MODEL_PRICES_PATH
        self.manifest_path = DEFAULT_MANIFEST_PATH
        self.eval_runs_dir = DEFAULT_EVAL_RUNS_DIR
        self.eval_set_path = DEFAULT_EVAL_SET_PATH
        self.progress_path = DEFAULT_PROGRESS_PATH

    def as_dict(self):
        return {"stale_days": self.stale_days, "model_prices_path": self.model_prices_path,
                "manifest_path": self.manifest_path, "eval_runs_dir": self.eval_runs_dir,
                "eval_set_path": self.eval_set_path, "progress_path": self.progress_path}
