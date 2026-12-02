"""
Fixed-size chunking: the Table Challenge baseline (tasks 5.1, 5.2).
Python 3.6 compatible.

FixedSizeCharChunker cuts text into exact character windows with a fixed
overlap. It ignores words, paragraphs and table rows on purpose: it is the
naive baseline (with PdfTextExtractor) that the table-aware method is measured
against. TableSafeChunker (F8, the Table Challenge) sits beside it, not instead
of it; chunks are stored per chunker name so both can coexist.

Sizes are characters, not tokens, because no tokenizer is chosen yet (it
depends on the embedding model decision).
"""

from bisect import bisect_right

from ingestion.ingestion_error_model import ERROR_EMPTY_CONTENT, IngestionStageError
from ingestion.ingestion_stage_contracts import ChunkingStage


class ChunkingError(IngestionStageError):
    """Raised by chunkers with a canonical ingestion error code."""


def make_chunk_id(document_id, chunker_name, chunk_index):
    # type: (str, str, int) -> str
    """Deterministic, so reprocessing a document produces the same IDs."""
    return "{0}:{1}:{2:05d}".format(document_id, chunker_name, chunk_index)


class _PageLocator(object):
    """Maps character offsets to 1-based PDF page numbers using page_spans."""

    def __init__(self, page_spans):
        # type: (list) -> None
        self._spans = sorted(page_spans, key=lambda span: span["start"])
        self._starts = [span["start"] for span in self._spans]

    def first_page(self, offset):
        # type: (int) -> int
        """Page containing offset; an offset in a page separator maps to the next non-empty page."""
        i = max(bisect_right(self._starts, offset) - 1, 0)
        while i + 1 < len(self._spans) and (
            offset >= self._spans[i]["end"] or self._spans[i]["start"] == self._spans[i]["end"]
        ):
            i += 1
        return self._spans[i]["page"]

    def last_page(self, offset):
        # type: (int) -> int
        """Page containing offset; an offset in a page separator maps to the previous page."""
        i = max(bisect_right(self._starts, offset) - 1, 0)
        while i > 0 and self._spans[i]["start"] == self._spans[i]["end"]:
            i -= 1  # skip empty pages
        return self._spans[i]["page"]


class FixedSizeCharChunker(ChunkingStage):
    """
    Baseline chunker: exact windows of chunk_size characters, each starting
    chunk_size - overlap characters after the previous one.

    Chunk shape:
    {
        "chunk_id": str, "document_id": str, "kb_id": str, "chunk_index": int,
        "text": str, "start": int, "end": int,
        "page_start": int|None, "page_end": int|None, "chunker": str
    }
    start/end are [start, end) offsets into full_text. Pages are set only when
    metadata carries PDF page_spans.
    """

    name = "fixed-size-char-baseline"

    def __init__(self, chunk_size, overlap):
        # type: (int, int) -> None
        if not isinstance(chunk_size, int) or chunk_size <= 0:
            raise ValueError("chunk_size must be a positive integer")
        if not isinstance(overlap, int) or overlap < 0 or overlap >= chunk_size:
            raise ValueError("overlap must be an integer >= 0 and < chunk_size")
        self.chunk_size = chunk_size
        self.overlap = overlap

    @classmethod
    def from_config(cls, config):
        return cls(config.chunk_size_chars, config.chunk_overlap_chars)

    def chunk_text(self, full_text, metadata=None):
        # type: (str, dict) -> list
        return list(self.iter_chunks(full_text, metadata))

    def iter_chunks(self, full_text, metadata=None):
        """
        Validate eagerly, then return a generator of chunks.

        Chunks are produced one at a time so long documents are never held as
        a full list of chunks; persistence consumes them in batches.
        """
        if not isinstance(full_text, str) or not full_text.strip():
            raise ChunkingError(ERROR_EMPTY_CONTENT, "Document has no text to chunk.")
        metadata = metadata or {}
        page_spans = metadata.get("page_spans")
        locator = _PageLocator(page_spans) if page_spans else None
        return self._generate(full_text, metadata.get("document_id"), metadata.get("kb_id"), locator)

    def _generate(self, full_text, document_id, kb_id, locator):
        step = self.chunk_size - self.overlap
        length = len(full_text)
        start = 0
        index = 0
        while True:
            end = min(start + self.chunk_size, length)
            yield {
                "chunk_id": make_chunk_id(document_id, self.name, index),
                "document_id": document_id,
                "kb_id": kb_id,
                "chunk_index": index,
                "text": full_text[start:end],
                "start": start,
                "end": end,
                "page_start": locator.first_page(start) if locator else None,
                "page_end": locator.last_page(end - 1) if locator else None,
                "chunker": self.name,
            }
            if end >= length:
                return
            start += step
            index += 1


CHUNK_TYPE_TEXT = "text"
CHUNK_TYPE_TABLE = "table"


def table_caption(document_name, page_start, page_end, title=""):
    """'Table from <document>, page N' (or 'pages N-M'), plus the document's own title if found."""
    if page_start is None:
        where = ""
    elif page_end is None or page_end == page_start:
        where = ", page {0}".format(page_start)
    else:
        where = ", pages {0}-{1}".format(page_start, page_end)
    caption = "Table from {0}{1}".format(document_name or "this document", where)
    return caption + (": " + title if title else "")


class TableSafeChunker(ChunkingStage):
    """
    Table Challenge chunker (F8): tables stay whole, text keeps the baseline windows.

    Reads metadata["tables"] from TableAwarePdfExtractor (offsets into
    full_text). Text between tables is cut by a FixedSizeCharChunker with the
    same size and overlap as the baseline. Each table becomes one chunk,
    "Table from <document>, page N[: <title>]" then the Markdown table, when
    that fits in chunk_size characters. A bigger table is split between rows,
    and every piece repeats the caption, the header row and the separator, so a
    row is never read without its column names. A single row longer than the
    limit gets a chunk of its own (rows are never cut). A table with no rows
    produces no chunk.

    Chunks have the baseline shape plus chunk_type ("text" or "table"). A
    document without tables (TXT, MD, a PDF without ruled tables) gets text
    chunks only, at the same windows as the baseline.
    """

    name = "table-aware"

    def __init__(self, chunk_size, overlap):
        # type: (int, int) -> None
        self._text_chunker = FixedSizeCharChunker(chunk_size, overlap)  # validates both
        self.chunk_size = chunk_size
        self.overlap = overlap

    @classmethod
    def from_config(cls, config):
        return cls(config.chunk_size_chars, config.chunk_overlap_chars)

    def chunk_text(self, full_text, metadata=None):
        # type: (str, dict) -> list
        return list(self.iter_chunks(full_text, metadata))

    def iter_chunks(self, full_text, metadata=None):
        """Validate eagerly, then return a generator of chunks."""
        if not isinstance(full_text, str) or not full_text.strip():
            raise ChunkingError(ERROR_EMPTY_CONTENT, "Document has no text to chunk.")
        metadata = metadata or {}
        page_spans = metadata.get("page_spans")
        locator = _PageLocator(page_spans) if page_spans else None
        tables = sorted(metadata.get("tables") or [], key=lambda table: table["start"])
        return self._generate(full_text, metadata, tables, locator)

    def _generate(self, full_text, metadata, tables, locator):
        document_id = metadata.get("document_id")
        kb_id = metadata.get("kb_id")
        name = metadata.get("original_filename")
        counter = [0]

        def make(text, start, end, page_start, page_end, chunk_type):
            index = counter[0]
            counter[0] += 1
            return {
                "chunk_id": make_chunk_id(document_id, self.name, index),
                "document_id": document_id,
                "kb_id": kb_id,
                "chunk_index": index,
                "text": text,
                "start": start,
                "end": end,
                "page_start": page_start,
                "page_end": page_end,
                "chunker": self.name,
                "chunk_type": chunk_type,
            }

        cursor = 0
        for table in tables:
            for piece in self._text_pieces(full_text, cursor, table["start"], locator):
                yield make(*piece, chunk_type=CHUNK_TYPE_TEXT)
            for piece in self._table_pieces(full_text, table, name):
                yield make(*piece, chunk_type=CHUNK_TYPE_TABLE)
            cursor = max(cursor, table["end"])
        for piece in self._text_pieces(full_text, cursor, len(full_text), locator):
            yield make(*piece, chunk_type=CHUNK_TYPE_TEXT)

    def _text_pieces(self, full_text, start, end, locator):
        """Baseline windows over full_text[start:end] (trimmed), with absolute offsets."""
        segment = full_text[start:end]
        if not segment.strip():
            return
        start += len(segment) - len(segment.lstrip())
        end -= len(segment) - len(segment.rstrip())
        for chunk in self._text_chunker.iter_chunks(full_text[start:end]):
            chunk_start = start + chunk["start"]
            chunk_end = start + chunk["end"]
            yield (
                chunk["text"], chunk_start, chunk_end,
                locator.first_page(chunk_start) if locator else None,
                locator.last_page(chunk_end - 1) if locator else None,
            )

    def _table_pieces(self, full_text, table, document_name):
        """(text, start, end, page_start, page_end) for one table: whole, or split by rows."""
        rows = table.get("row_spans") or []
        if not rows:
            return
        header = full_text[table["start"]:table["header_end"]]
        caption = table_caption(document_name, table.get("page_start"), table.get("page_end"),
                                table.get("title") or "")
        prefix = caption + "\n" + header
        row_texts = [full_text[row["start"]:row["end"]] for row in rows]
        whole = prefix + "\n" + "\n".join(row_texts)
        if len(whole) <= self.chunk_size:
            yield whole, table["start"], table["end"], table.get("page_start"), table.get("page_end")
            return
        group = []
        size = len(prefix)
        for row, text in zip(rows, row_texts):
            if group and size + 1 + len(text) > self.chunk_size:
                yield self._table_piece(prefix, group)
                group = []
                size = len(prefix)
            group.append((row, text))
            size += 1 + len(text)
        if group:
            yield self._table_piece(prefix, group)

    @staticmethod
    def _table_piece(prefix, group):
        text = prefix + "\n" + "\n".join(row_text for _row, row_text in group)
        pages = [row["page"] for row, _text in group if row.get("page") is not None]
        return (
            text, group[0][0]["start"], group[-1][0]["end"],
            min(pages) if pages else None, max(pages) if pages else None,
        )
