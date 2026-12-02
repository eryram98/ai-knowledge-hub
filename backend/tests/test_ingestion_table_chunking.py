"""TableSafeChunker (F8): tables whole or split by rows with the header repeated, text as the baseline."""

import os
import sys
import unittest

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(CURRENT_DIR), "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from ingestion.ingestion_chunking import (
    ChunkingError,
    FixedSizeCharChunker,
    TableSafeChunker,
    make_chunk_id,
    table_caption,
)
from ingestion.ingestion_error_model import ERROR_EMPTY_CONTENT
from ingestion.ingestion_table_extraction import table_markdown_lines

HEADER = ["Purpose", "Approver"]


def document(before, rows, after, page=3, row_pages=None, title="", header=HEADER):
    """(full_text, metadata) shaped like TableAwarePdfExtractor's output: one page, one table."""
    header_line, separator, row_lines = table_markdown_lines(header, rows)
    text = before + "\n\n"
    start = len(text)
    text += header_line + "\n" + separator
    header_end = len(text)
    spans = []
    for index, line in enumerate(row_lines):
        text += "\n"
        spans.append({"start": len(text), "end": len(text) + len(line),
                      "page": (row_pages or [page] * len(rows))[index]})
        text += line
    end = len(text)
    text += "\n\n" + after
    pages = [span["page"] for span in spans] or [page]
    table = {"start": start, "end": end, "header_end": header_end, "page_start": min(pages + [page]),
             "page_end": max(pages), "title": title, "column_count": len(header), "row_count": len(rows),
             "row_spans": spans}
    metadata = {"page_spans": [{"page": page, "start": 0, "end": len(text)}], "tables": [table],
                "document_id": "doc-1", "kb_id": "it_policies", "original_filename": "Process_UserData.pdf"}
    return text, metadata


class TestTableSafeChunker(unittest.TestCase):
    def test_small_table_is_one_chunk_with_its_caption(self):
        text, metadata = document("Who signs off on what.", [["Criminal", "UTD Attorney"]], "Closing text.",
                                  title="Table 1. Approvals")
        chunks = TableSafeChunker(1000, 200).chunk_text(text, metadata)
        self.assertEqual([chunk["chunk_type"] for chunk in chunks], ["text", "table", "text"])
        table = chunks[1]
        self.assertEqual(table["text"], "\n".join([
            "Table from Process_UserData.pdf, page 3: Table 1. Approvals",
            "| Purpose | Approver |", "| --- | --- |", "| Criminal | UTD Attorney |",
        ]))
        self.assertEqual((table["start"], table["end"]), (metadata["tables"][0]["start"], metadata["tables"][0]["end"]))
        self.assertEqual((table["page_start"], table["page_end"]), (3, 3))
        self.assertEqual(chunks[0]["text"], "Who signs off on what.")
        self.assertEqual(chunks[2]["text"], "Closing text.")
        self.assertEqual([chunk["chunk_index"] for chunk in chunks], [0, 1, 2])
        self.assertEqual(chunks[1]["chunk_id"], make_chunk_id("doc-1", "table-aware", 1))
        for chunk in chunks:
            self.assertEqual((chunk["chunker"], chunk["document_id"], chunk["kb_id"]),
                             ("table-aware", "doc-1", "it_policies"))

    def test_oversize_table_is_split_by_rows_with_the_header_in_every_chunk(self):
        rows = [["Purpose {0}".format(i), "Approver number {0} of the list".format(i)] for i in range(30)]
        text, metadata = document("Intro.", rows, "End.")
        chunks = [c for c in TableSafeChunker(300, 50).chunk_text(text, metadata) if c["chunk_type"] == "table"]
        self.assertGreater(len(chunks), 1)
        seen_rows = []
        for chunk in chunks:
            lines = chunk["text"].split("\n")
            self.assertEqual(lines[:3], ["Table from Process_UserData.pdf, page 3",
                                         "| Purpose | Approver |", "| --- | --- |"])
            self.assertLessEqual(len(chunk["text"]), 300)
            seen_rows.extend(lines[3:])
        self.assertEqual(seen_rows, table_markdown_lines(HEADER, rows)[2])  # every row once, in order
        spans = metadata["tables"][0]["row_spans"]
        self.assertEqual(chunks[0]["start"], spans[0]["start"])
        self.assertEqual(chunks[-1]["end"], spans[-1]["end"])

    def test_a_row_longer_than_the_limit_gets_its_own_chunk_uncut(self):
        long_value = "x" * 400
        text, metadata = document("Intro.", [["a", "short"], ["b", long_value], ["c", "short"]], "End.")
        chunks = [c for c in TableSafeChunker(200, 20).chunk_text(text, metadata) if c["chunk_type"] == "table"]
        self.assertEqual(len(chunks), 3)
        self.assertTrue(chunks[1]["text"].endswith("| b | {0} |".format(long_value)))
        self.assertGreater(len(chunks[1]["text"]), 200)
        self.assertIn("| Purpose | Approver |", chunks[1]["text"])

    def test_split_cross_page_table_cites_the_rows_pages(self):
        rows = [["Board {0}".format(i), "{0} mA with a long description".format(i)] for i in range(12)]
        text, metadata = document("Intro.", rows, "End.", page=14, row_pages=[14] * 6 + [15] * 6)
        chunks = [c for c in TableSafeChunker(250, 20).chunk_text(text, metadata) if c["chunk_type"] == "table"]
        self.assertTrue(all(c["text"].startswith("Table from Process_UserData.pdf, pages 14-15") for c in chunks))
        self.assertEqual((chunks[0]["page_start"], chunks[-1]["page_end"]), (14, 15))
        self.assertEqual(chunks[-1]["page_start"], 15)

    def test_empty_table_produces_no_chunk(self):
        text, metadata = document("Intro text.", [], "Outro text.")
        chunks = TableSafeChunker(1000, 200).chunk_text(text, metadata)
        self.assertEqual([chunk["chunk_type"] for chunk in chunks], ["text", "text"])
        self.assertNotIn("| Purpose |", "".join(chunk["text"] for chunk in chunks))

    def test_text_around_tables_uses_the_baseline_windows(self):
        before = "".join("Sentence {0:03d}. ".format(i) for i in range(60))
        text, metadata = document(before, [["a", "b"]], "End.")
        chunks = TableSafeChunker(100, 20).chunk_text(text, metadata)
        baseline = FixedSizeCharChunker(100, 20).chunk_text(before.strip())
        text_chunks = [c for c in chunks if c["chunk_type"] == "text" and c["start"] < metadata["tables"][0]["start"]]
        self.assertEqual([c["text"] for c in text_chunks], [c["text"] for c in baseline])
        for chunk in text_chunks:
            self.assertEqual(text[chunk["start"]:chunk["end"]], chunk["text"])
            self.assertEqual((chunk["page_start"], chunk["page_end"]), (3, 3))

    def test_without_tables_it_matches_the_baseline(self):
        text = "".join("Line {0}. ".format(i) for i in range(200)).strip()  # extracted text is stripped
        spans = [{"page": 1, "start": 0, "end": 900}, {"page": 2, "start": 902, "end": len(text)}]
        ours = TableSafeChunker(250, 50).chunk_text(text, {"page_spans": spans})
        baseline = FixedSizeCharChunker(250, 50).chunk_text(text, {"page_spans": spans})
        keys = ("text", "start", "end", "page_start", "page_end", "chunk_index")
        self.assertEqual([tuple(c[k] for k in keys) for c in ours], [tuple(c[k] for k in keys) for c in baseline])
        self.assertEqual({c["chunk_type"] for c in ours}, {"text"})

    def test_txt_without_pages_has_no_page_numbers(self):
        chunks = TableSafeChunker(50, 10).chunk_text("Plain text without any pages at all, long enough.")
        self.assertEqual({(c["page_start"], c["page_end"]) for c in chunks}, {(None, None)})

    def test_empty_text_and_bad_sizes_are_rejected(self):
        with self.assertRaises(ChunkingError) as caught:
            TableSafeChunker(100, 10).iter_chunks("   ")
        self.assertEqual(caught.exception.error_code, ERROR_EMPTY_CONTENT)
        with self.assertRaises(ValueError):
            TableSafeChunker(100, 100)
        with self.assertRaises(ValueError):
            TableSafeChunker(0, 0)

    def test_from_config_uses_the_baseline_sizes(self):
        config = type("Config", (), {"chunk_size_chars": 800, "chunk_overlap_chars": 100})()
        chunker = TableSafeChunker.from_config(config)
        self.assertEqual((chunker.chunk_size, chunker.overlap, chunker.name), (800, 100, "table-aware"))


class TestTableCaption(unittest.TestCase):
    def test_caption_forms(self):
        self.assertEqual(table_caption("a.pdf", 3, 3), "Table from a.pdf, page 3")
        self.assertEqual(table_caption("a.pdf", 14, 15, "Table 2. Popcorn"),
                         "Table from a.pdf, pages 14-15: Table 2. Popcorn")
        self.assertEqual(table_caption(None, None, None), "Table from this document")


if __name__ == "__main__":
    unittest.main()
