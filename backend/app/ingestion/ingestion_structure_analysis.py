"""Rule-based structure analysis and chunking-strategy recommendation (F9).

Runs after extraction, for every document, whatever strategy was applied. It
measures five things and maps them to a recommended strategy with a one-line
reason. No LLM: the same document always gets the same answer, and the rules
can be read and argued with.

Measures (on the table-aware view of a PDF, so the recommendation doesn't
depend on the strategy that was applied):
  page_count        pages (None for TXT and MD)
  table_count       ruled tables pdfplumber found (after the F8 filters)
  table_char_share  share of the text's characters that sit in those tables
  heading_density   heading-like lines per 1,000 words
  avg_line_length   mean characters per non-empty line outside tables

Rules, first match wins (thresholds are module constants, set on our corpus on
2026-12-01, see docs/TABLE_CHALLENGE.md):
  1. no text                                           -> baseline
  2. not a PDF                                         -> baseline (table_aware only changes PDFs)
  3. no tables                                         -> baseline
  4. table_char_share >= TABLE_SHARE_THRESHOLD         -> table_aware
  5. table_count >= TABLE_COUNT_THRESHOLD              -> table_aware
  6. tables and avg_line_length < SHORT_LINE_THRESHOLD -> table_aware (dense, list-like layout)
  7. otherwise                                         -> baseline (a few small tables)
"""

import re

from ingestion.ingestion_text_extraction import normalize_file_type

STRATEGY_BASELINE = "baseline"
STRATEGY_TABLE_AWARE = "table_aware"

TABLE_SHARE_THRESHOLD = 0.15
TABLE_COUNT_THRESHOLD = 3
SHORT_LINE_THRESHOLD = 45
MAX_HEADING_CHARS = 60

_NUMBERED_HEADING = re.compile(r"^\d+(\.\d+)*\.?\s+[A-Z]")
_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def is_heading(line):
    """A short line that looks like a heading: numbered ("3.2 Power"), ALL CAPS or Title Case."""
    line = line.strip()
    if line.startswith("#"):
        return True
    if not (3 <= len(line) <= MAX_HEADING_CHARS) or line.startswith("|") or line[-1] in ".,;:":
        return False
    if _NUMBERED_HEADING.match(line):
        return True
    words = _WORD.findall(line)
    if not words:
        return False
    letters = "".join(words)
    if len(letters) >= 2 and letters.isupper():
        return True
    long_words = [word for word in words if len(word) >= 4]
    return (
        len(words) <= 8 and bool(long_words)
        and sum(1 for word in long_words if word[0].isupper()) >= 0.6 * len(long_words)
    )


def _text_outside_tables(full_text, tables):
    pieces = []
    cursor = 0
    for table in sorted(tables, key=lambda table: table["start"]):
        pieces.append(full_text[cursor:table["start"]])
        cursor = max(cursor, table["end"])
    pieces.append(full_text[cursor:])
    return "\n".join(pieces)


def measure(full_text, metadata):
    """The five measures for extracted text and its metadata (tables from the F8 extractor, if any)."""
    tables = metadata.get("tables") or []
    text = full_text or ""
    table_chars = sum(table["end"] - table["start"] for table in tables)
    outside = _text_outside_tables(text, tables)
    lines = [line.strip() for line in outside.split("\n") if line.strip()]
    words = len(_WORD.findall(outside))
    headings = sum(1 for line in lines if is_heading(line))
    return {
        "page_count": metadata.get("page_count"),
        "table_count": len(tables),
        "table_char_share": round(table_chars / float(len(text)), 3) if text else 0.0,
        "heading_density": round(headings * 1000.0 / words, 1) if words else 0.0,
        "avg_line_length": round(sum(len(line) for line in lines) / float(len(lines)), 1) if lines else 0.0,
    }


def recommend(measures, file_type):
    """(strategy, one-line reason) from the measures; the rules are in the module docstring."""
    tables = measures["table_count"]
    share = measures["table_char_share"]
    line_length = measures["avg_line_length"]
    percent = "{0:.0f}%".format(share * 100)
    if not line_length and not tables:
        return STRATEGY_BASELINE, "No text to analyze; fixed-size chunks."
    if normalize_file_type(file_type) != ".pdf":
        return STRATEGY_BASELINE, "Not a PDF: table-aware extraction only changes PDFs, so fixed-size chunks."
    if not tables:
        return STRATEGY_BASELINE, (
            "No ruled tables in {0} page(s); running text (avg {1:.0f} chars per line) suits "
            "fixed-size chunks with overlap.".format(measures["page_count"] or 0, line_length)
        )
    plural = "table" if tables == 1 else "tables"
    if share >= TABLE_SHARE_THRESHOLD:
        return STRATEGY_TABLE_AWARE, (
            "{0} {1} {2} {3} of the text; keep each table whole with its header.".format(
                tables, plural, "holds" if tables == 1 else "hold", percent)
        )
    if tables >= TABLE_COUNT_THRESHOLD:
        return STRATEGY_TABLE_AWARE, (
            "{0} tables ({1} of the text); fixed-size windows would cut rows off from their "
            "headers.".format(tables, percent)
        )
    if line_length < SHORT_LINE_THRESHOLD:
        return STRATEGY_TABLE_AWARE, (
            "{0} {1} in dense, list-like text (avg {2:.0f} chars per line); keep the tables "
            "whole.".format(tables, plural, line_length)
        )
    return STRATEGY_BASELINE, (
        "Only {0} small {1} ({2} of the text) in running prose; fixed-size chunks are "
        "enough.".format(tables, plural, percent)
    )


class StructureAnalyzer(object):
    """analyze(file_path, file_type, full_text, metadata) -> measures + recommendation + reason.

    When the applied extractor already found tables (metadata["tables"]), they
    are used as is. For a PDF extracted without table detection (the baseline),
    the table-aware extractor reads the file once more, so the recommendation is
    the same whichever strategy was applied. Raises on failure; the pipeline
    records the failure instead of failing the document.
    """

    def __init__(self, table_extractor=None):
        self._table_extractor = table_extractor

    def _tables_view(self, file_path, file_type, full_text, metadata):
        if "tables" in metadata or normalize_file_type(file_type) != ".pdf":
            return full_text, metadata
        extractor = self._table_extractor
        if extractor is None:
            from ingestion.ingestion_table_extraction import TableAwarePdfExtractor
            extractor = self._table_extractor = TableAwarePdfExtractor()
        view = extractor.extract_text(file_path, ".pdf")
        return view["full_text"], view["metadata"]

    def analyze(self, file_path, file_type, full_text, metadata):
        text, view_metadata = self._tables_view(file_path, file_type, full_text, metadata or {})
        measures = measure(text, view_metadata)
        if measures["page_count"] is None:
            measures["page_count"] = (metadata or {}).get("page_count")
        strategy, reason = recommend(measures, file_type)
        result = dict(measures)
        result["recommended_strategy"] = strategy
        result["reason"] = reason
        return result
