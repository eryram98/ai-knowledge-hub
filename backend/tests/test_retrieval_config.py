"""RetrievalConfig (F3, F7): RETRIEVAL_TOP_K, RERANK_ENABLED and RERANK_CANDIDATES, with safe defaults."""

import os
import sys
import unittest
from unittest.mock import patch

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from retrieval.retrieval_config import (
    DEFAULT_RERANK_CANDIDATES,
    DEFAULT_RERANK_ENABLED,
    DEFAULT_RETRIEVAL_TOP_K,
    RetrievalConfig,
)


class TestRetrievalConfig(unittest.TestCase):
    def config_with(self, value):
        with patch.dict(os.environ, {"RETRIEVAL_TOP_K": value}):
            return RetrievalConfig()

    def test_default_is_20(self):
        self.assertEqual(DEFAULT_RETRIEVAL_TOP_K, 20)
        self.assertEqual(self.config_with("").top_k, 20)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(RetrievalConfig().top_k, 20)

    def test_env_override(self):
        self.assertEqual(self.config_with("35").top_k, 35)
        self.assertEqual(self.config_with(" 7 ").top_k, 7)
        with patch.dict(os.environ, {"RETRIEVAL_TOP_K": "35", "RERANK_ENABLED": "", "RERANK_CANDIDATES": ""}):
            self.assertEqual(RetrievalConfig().as_dict(),
                             {"top_k": 35, "rerank_enabled": True, "rerank_candidates": 20})

    def test_invalid_values_fall_back_with_a_warning(self):
        for value in ("abc", "0", "-3", "2.5"):
            with self.subTest(value=value):
                with self.assertLogs("retrieval.retrieval_config", level="WARNING"):
                    self.assertEqual(self.config_with(value).top_k, 20)


class TestRerankConfig(unittest.TestCase):
    def config_with(self, **values):
        with patch.dict(os.environ, values):
            return RetrievalConfig()

    def test_defaults_are_on_and_20(self):
        self.assertIs(DEFAULT_RERANK_ENABLED, True)
        self.assertEqual(DEFAULT_RERANK_CANDIDATES, 20)
        with patch.dict(os.environ, {}, clear=True):
            config = RetrievalConfig()
        self.assertIs(config.rerank_enabled, True)
        self.assertEqual(config.rerank_candidates, 20)
        config = self.config_with(RERANK_ENABLED="  ", RERANK_CANDIDATES="")
        self.assertIs(config.rerank_enabled, True)
        self.assertEqual(config.rerank_candidates, 20)

    def test_enabled_words(self):
        for value, expected in (("false", False), ("0", False), ("No", False), (" OFF ", False),
                                ("true", True), ("1", True), ("YES", True), ("on", True)):
            with self.subTest(value=value):
                self.assertIs(self.config_with(RERANK_ENABLED=value).rerank_enabled, expected)

    def test_invalid_enabled_value_keeps_the_default_with_a_warning(self):
        with self.assertLogs("retrieval.retrieval_config", level="WARNING"):
            self.assertIs(self.config_with(RERANK_ENABLED="maybe").rerank_enabled, True)

    def test_candidates_override_and_invalid_values(self):
        self.assertEqual(self.config_with(RERANK_CANDIDATES="30").rerank_candidates, 30)
        self.assertEqual(self.config_with(RERANK_CANDIDATES="100").rerank_candidates, 100)
        for value in ("abc", "0", "-5", "101", "2.5"):
            with self.subTest(value=value):
                with self.assertLogs("retrieval.retrieval_config", level="WARNING"):
                    self.assertEqual(self.config_with(RERANK_CANDIDATES=value).rerank_candidates, 20)


if __name__ == "__main__":
    unittest.main()
