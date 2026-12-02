"""scripts/index_stats.py (F8): chunk counts and size on disk from a temp DB, no API and no network."""

import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import index_stats

SCHEMA = """
CREATE TABLE ingestion_documents (document_id TEXT PRIMARY KEY, kb_id TEXT, ingestion_status TEXT);
CREATE TABLE document_texts (document_id TEXT PRIMARY KEY, kb_id TEXT, chunking_strategy TEXT);
CREATE TABLE document_chunks (chunk_id TEXT PRIMARY KEY, document_id TEXT, kb_id TEXT, text TEXT,
                              chunk_type TEXT NOT NULL DEFAULT 'text');
"""


def make_instance(root, with_chunk_type=True):
    schema = SCHEMA if with_chunk_type else SCHEMA.replace(",\n                              chunk_type TEXT NOT NULL "
                                                           "DEFAULT 'text'", "")
    with closing(sqlite3.connect(os.path.join(root, "ingestion.sqlite3"))) as conn, conn:
        conn.executescript(schema)
        conn.executemany("INSERT INTO ingestion_documents VALUES (?, ?, ?)", [
            ("d1", "hw", "success"), ("d2", "hw", "success"), ("d3", "it", "success"), ("d4", "it", "failed")])
        conn.executemany("INSERT INTO document_texts VALUES (?, ?, ?)", [
            ("d1", "hw", "table_aware"), ("d2", "hw", "baseline"), ("d3", "it", "table_aware")])
        rows = [("c1", "d1", "hw", "abcd", "text"), ("c2", "d1", "hw", "| a |", "table"),
                ("c3", "d2", "hw", "xy", "text"),
                ("c4", "d3", "it", "policy", "text"), ("c5", "d4", "it", "failed doc", "text")]
        if with_chunk_type:
            conn.executemany("INSERT INTO document_chunks VALUES (?, ?, ?, ?, ?)", rows)
        else:
            conn.executemany("INSERT INTO document_chunks VALUES (?, ?, ?, ?)", [row[:4] for row in rows])
    os.makedirs(os.path.join(root, "chroma", "seg"))
    with open(os.path.join(root, "chroma", "seg", "data.bin"), "wb") as handle:
        handle.write(b"x" * 2048)


class IndexStatsTest(unittest.TestCase):
    def test_counts_success_documents_per_kb_and_sizes_on_disk(self):
        with tempfile.TemporaryDirectory() as root:
            make_instance(root)
            stats = index_stats.collect(root)
            db_size = os.path.getsize(os.path.join(root, "ingestion.sqlite3"))
        self.assertEqual(stats["kbs"]["hw"], {"documents": 2, "chunks": 3, "table_chunks": 1, "chunk_chars": 11,
                                              "strategies": ["baseline", "table_aware"]})
        self.assertEqual(stats["kbs"]["it"], {"documents": 1, "chunks": 1, "table_chunks": 0, "chunk_chars": 6,
                                              "strategies": ["table_aware"]})  # the failed document is left out
        self.assertEqual(stats["totals"]["chunks"], 4)
        self.assertEqual(stats["totals"]["table_chunks"], 1)
        self.assertEqual(stats["totals"]["chroma_bytes"], 2048)
        self.assertEqual(stats["totals"]["sqlite_bytes"], db_size)
        text = "\n".join(index_stats.format_stats(stats, "table_aware"))
        self.assertIn("Index statistics (table_aware)", text)
        self.assertIn("Chroma on disk: 0.00 MB", text)

    def test_a_db_from_before_f8_counts_no_table_chunks(self):
        with tempfile.TemporaryDirectory() as root:
            make_instance(root, with_chunk_type=False)
            stats = index_stats.collect(root)
        self.assertEqual(stats["totals"]["table_chunks"], 0)
        self.assertEqual(stats["totals"]["chunks"], 4)

    def test_missing_db_is_reported(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(FileNotFoundError):
                index_stats.collect(root)
            self.assertEqual(1, index_stats.main(["--instance-dir", root]))

    def test_save_writes_json_with_the_label(self):
        with tempfile.TemporaryDirectory() as root:
            path = index_stats.save_stats({"kbs": {}, "totals": {}}, runs_dir=root, label="baseline")
            self.assertTrue(os.path.basename(path).startswith("index_stats_baseline_"))
            with open(path, encoding="utf-8") as handle:
                self.assertIn('"label": "baseline"', handle.read())


if __name__ == "__main__":
    unittest.main()
