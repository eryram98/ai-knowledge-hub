"""Index statistics for the Table Challenge (F8): chunks, table chunks and size on disk, per KB.

    .venv\\Scripts\\python scripts\\index_stats.py --label baseline

Reads the dev DB read-only (no API needed, no LLM) and measures the Chroma directory and the SQLite
files. Run it right after scripts\\seed_corpus.py, once per strategy, to compare the strategies. It
prints a table and saves a JSON file under data/eval/runs/ (git-ignored). BM25 lives in memory, so its
size on disk is 0.
"""

import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import demo_common

DB_NAME = "ingestion.sqlite3"
DB_FILE_NAMES = (DB_NAME, DB_NAME + "-wal", DB_NAME + "-shm")


def directory_bytes(path):
    """Total size of the files under path (0 if it doesn't exist)."""
    total = 0
    for root, _dirs, names in os.walk(path):
        for name in names:
            total += os.path.getsize(os.path.join(root, name))
    return total


def kb_stats(database_path):
    """{kb_id: {documents, chunks, table_chunks, chunk_chars, strategies}} for documents in success."""
    uri = "file:{0}?mode=ro".format(database_path.replace("\\", "/"))
    with closing(sqlite3.connect(uri, uri=True)) as connection, connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(document_chunks)")}
        table_expr = "SUM(c.chunk_type = 'table')" if "chunk_type" in columns else "0"
        strategy_columns = {row[1] for row in connection.execute("PRAGMA table_info(document_texts)")}
        rows = connection.execute(
            "SELECT d.kb_id, COUNT(DISTINCT d.document_id), COUNT(c.chunk_id), COALESCE({0}, 0), "
            "COALESCE(SUM(LENGTH(c.text)), 0) FROM ingestion_documents AS d "
            "LEFT JOIN document_chunks AS c ON c.document_id = d.document_id "
            "WHERE d.ingestion_status = 'success' GROUP BY d.kb_id ORDER BY d.kb_id".format(table_expr)
        ).fetchall()
        stats = {kb_id: {"documents": documents, "chunks": chunks, "table_chunks": tables, "chunk_chars": chars,
                         "strategies": []}
                 for kb_id, documents, chunks, tables, chars in rows}
        if "chunking_strategy" in strategy_columns:
            for kb_id, strategy in connection.execute(
                    "SELECT DISTINCT t.kb_id, t.chunking_strategy FROM document_texts AS t "
                    "JOIN ingestion_documents AS d ON d.document_id = t.document_id "
                    "WHERE d.ingestion_status = 'success' ORDER BY t.kb_id, t.chunking_strategy"):
                if kb_id in stats:
                    stats[kb_id]["strategies"].append(strategy or "unrecorded")
    return stats


def collect(instance_dir):
    database_path = os.path.join(instance_dir, DB_NAME)
    if not os.path.isfile(database_path):
        raise FileNotFoundError("No dev DB at {0}. Seed it first (scripts\\seed_corpus.py).".format(database_path))
    kbs = kb_stats(database_path)
    totals = {key: sum(kb[key] for kb in kbs.values())
              for key in ("documents", "chunks", "table_chunks", "chunk_chars")}
    totals["chroma_bytes"] = directory_bytes(os.path.join(instance_dir, "chroma"))
    totals["sqlite_bytes"] = sum(os.path.getsize(os.path.join(instance_dir, name)) for name in DB_FILE_NAMES
                                 if os.path.isfile(os.path.join(instance_dir, name)))
    return {"kbs": kbs, "totals": totals}


def format_stats(stats, label=None):
    lines = ["Index statistics{0}".format(" ({0})".format(label) if label else "")]
    lines.append("  {0:<14} {1:>5} {2:>7} {3:>12} {4:>12}  {5}".format(
        "KB", "docs", "chunks", "table chunks", "chunk chars", "strategies"))
    for kb_id, kb in stats["kbs"].items():
        lines.append("  {0:<14} {1:>5} {2:>7} {3:>12} {4:>12}  {5}".format(
            kb_id, kb["documents"], kb["chunks"], kb["table_chunks"], kb["chunk_chars"],
            ", ".join(kb["strategies"]) or "-"))
    totals = stats["totals"]
    lines.append("  {0:<14} {1:>5} {2:>7} {3:>12} {4:>12}".format(
        "total", totals["documents"], totals["chunks"], totals["table_chunks"], totals["chunk_chars"]))
    lines.append("  Chroma on disk: {0:.2f} MB; SQLite (with WAL): {1:.2f} MB; BM25: in memory".format(
        totals["chroma_bytes"] / 1048576.0, totals["sqlite_bytes"] / 1048576.0))
    return lines


def save_stats(stats, runs_dir=demo_common.EVAL_RUNS_DIR, label=None):
    os.makedirs(runs_dir, exist_ok=True)
    path = os.path.join(runs_dir, "index_stats_{0}{1}.json".format(
        label + "_" if label else "", datetime.now().strftime("%Y%m%d_%H%M%S")))
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(dict(stats, label=label), handle, indent=2)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", help="a name for this measurement, for example baseline or table_aware")
    parser.add_argument("--instance-dir", default=demo_common.INSTANCE_DIR)
    args = parser.parse_args(argv)
    try:
        stats = collect(args.instance_dir)
    except FileNotFoundError as exc:
        print(exc)
        return 1
    for line in format_stats(stats, args.label):
        print(line)
    print("Saved " + save_stats(stats, label=args.label))
    return 0


if __name__ == "__main__":
    sys.exit(main())
