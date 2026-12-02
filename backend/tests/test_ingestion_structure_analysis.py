"""Structure analysis and strategy recommendation rules (F9), and the strategy builder (F8)."""

import os
import sys
import unittest

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(CURRENT_DIR), "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from ingestion.ingestion_chunking import FixedSizeCharChunker, TableSafeChunker
from ingestion.ingestion_config_manager import IngestionConfig
from ingestion.ingestion_strategy import build_strategy
from ingestion.ingestion_structure_analysis import (
    SHORT_LINE_THRESHOLD,
    TABLE_COUNT_THRESHOLD,
    TABLE_SHARE_THRESHOLD,
    StructureAnalyzer,
    is_heading,
    measure,
    recommend,
)
from ingestion.ingestion_table_extraction import TableAwarePdfExtractor
from ingestion.ingestion_text_extraction import PdfTextExtractor


def measures(tables=0, share=0.0, line=60.0, pages=10):
    return {"page_count": pages, "table_count": tables, "table_char_share": share,
            "heading_density": 10.0, "avg_line_length": line}


class TestRecommendationRules(unittest.TestCase):
    def assert_strategy(self, values, expected, file_type=".pdf"):
        strategy, reason = recommend(values, file_type)
        self.assertEqual(strategy, expected, reason)
        self.assertTrue(reason and "\n" not in reason)
        return reason

    def test_no_tables_is_baseline(self):
        reason = self.assert_strategy(measures(), "baseline")
        self.assertIn("No ruled tables in 10 page(s)", reason)

    def test_table_share_at_the_threshold_is_table_aware(self):
        reason = self.assert_strategy(measures(tables=1, share=TABLE_SHARE_THRESHOLD), "table_aware")
        self.assertEqual(reason, "1 table holds 15% of the text; keep each table whole with its header.")

    def test_table_count_at_the_threshold_is_table_aware(self):
        reason = self.assert_strategy(measures(tables=TABLE_COUNT_THRESHOLD, share=0.03), "table_aware")
        self.assertTrue(reason.startswith("3 tables (3% of the text)"))

    def test_few_small_tables_in_long_lines_is_baseline(self):
        values = measures(tables=TABLE_COUNT_THRESHOLD - 1, share=TABLE_SHARE_THRESHOLD - 0.001,
                          line=SHORT_LINE_THRESHOLD)
        reason = self.assert_strategy(values, "baseline")
        self.assertTrue(reason.startswith("Only 2 small tables"))

    def test_few_tables_in_short_lines_is_table_aware(self):
        values = measures(tables=1, share=0.05, line=SHORT_LINE_THRESHOLD - 0.1)
        self.assertIn("list-like", self.assert_strategy(values, "table_aware"))

    def test_not_a_pdf_is_baseline(self):
        self.assert_strategy(measures(tables=5, share=0.5), "baseline", file_type=".md")

    def test_no_text_is_baseline(self):
        self.assert_strategy(measures(line=0.0), "baseline")


class TestMeasures(unittest.TestCase):
    def test_measures_count_tables_and_text_outside_them(self):
        text = "1 INTRODUCTION\nThe board has a regulator that accepts a wide input range.\n\n| a | b |\n| --- | --- |"
        table_start = text.index("| a |")
        values = measure(text, {"page_count": 2, "tables": [{"start": table_start, "end": len(text)}]})
        self.assertEqual(values["page_count"], 2)
        self.assertEqual(values["table_count"], 1)
        self.assertEqual(values["table_char_share"], round((len(text) - table_start) / float(len(text)), 3))
        lines = ["1 INTRODUCTION", "The board has a regulator that accepts a wide input range."]
        self.assertEqual(values["avg_line_length"], round(sum(map(len, lines)) / 2.0, 1))
        self.assertEqual(values["heading_density"], round(1000.0 / 12, 1))  # 1 heading, 12 words outside tables

    def test_empty_text(self):
        self.assertEqual(measure("", {}), {"page_count": None, "table_count": 0, "table_char_share": 0.0,
                                           "heading_density": 0.0, "avg_line_length": 0.0})

    def test_heading_shapes(self):
        for line in ("3.2 Power supply", "ELECTRICAL SPECIFICATION", "Pin Locations", "# Overview"):
            self.assertTrue(is_heading(line), line)
        for line in ("This sentence ends with a period.", "| a | b |", "x" * 70, "12", "and then the board"):
            self.assertFalse(is_heading(line), line)


class FakeTableExtractor(object):
    def __init__(self):
        self.calls = []

    def extract_text(self, file_path, file_type):
        self.calls.append(file_path)
        text = "Intro line of running text.\n\n| a | b |\n| --- | --- |\n| 1 | 2 |"
        start = text.index("| a |")
        return {"full_text": text, "metadata": {"page_count": 1, "tables": [{"start": start, "end": len(text)}]}}


class TestStructureAnalyzer(unittest.TestCase):
    def test_uses_tables_already_found_without_reading_the_file_again(self):
        extractor = FakeTableExtractor()
        text = "Some text.\n\n| a | b |\n| --- | --- |\n| 1 | 2 |"
        start = text.index("| a |")
        result = StructureAnalyzer(extractor).analyze(
            "doc.pdf", ".pdf", text, {"page_count": 1, "tables": [{"start": start, "end": len(text)}]})
        self.assertEqual(extractor.calls, [])
        self.assertEqual((result["table_count"], result["recommended_strategy"]), (1, "table_aware"))
        self.assertIn("reason", result)

    def test_baseline_pdf_is_read_for_tables_so_the_advice_does_not_depend_on_the_strategy(self):
        extractor = FakeTableExtractor()
        result = StructureAnalyzer(extractor).analyze("doc.pdf", ".pdf", "baseline text", {"page_count": 1})
        self.assertEqual(extractor.calls, ["doc.pdf"])
        self.assertEqual((result["table_count"], result["recommended_strategy"]), (1, "table_aware"))

    def test_markdown_is_not_read_again(self):
        extractor = FakeTableExtractor()
        result = StructureAnalyzer(extractor).analyze("a.md", ".md", "# Title\n\nText here.", {"heading_count": 1})
        self.assertEqual(extractor.calls, [])
        self.assertEqual(result["recommended_strategy"], "baseline")
        self.assertIsNone(result["page_count"])


class TestBuildStrategy(unittest.TestCase):
    def test_both_strategies(self):
        config = IngestionConfig()
        baseline = build_strategy("baseline", config)
        self.assertIsInstance(baseline.chunker, FixedSizeCharChunker)
        self.assertIsInstance(baseline.extractor._extractors[".pdf"], PdfTextExtractor)
        table_aware = build_strategy("table_aware", config)
        self.assertIsInstance(table_aware.chunker, TableSafeChunker)
        self.assertIsInstance(table_aware.extractor._extractors[".pdf"], TableAwarePdfExtractor)
        self.assertEqual(table_aware.extractor.supported_types(), (".md", ".pdf", ".txt"))
        self.assertEqual((baseline.name, table_aware.name), ("baseline", "table_aware"))

    def test_unknown_strategy_raises(self):
        with self.assertRaises(ValueError):
            build_strategy("semantic", IngestionConfig())


if __name__ == "__main__":
    unittest.main()
