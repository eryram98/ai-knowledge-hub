"""Table-aware PDF extraction for the Table Challenge (F8).

TableAwarePdfExtractor sits beside the baseline PdfTextExtractor (which stays
unchanged): it finds ruled tables with pdfplumber and writes each one into
full_text as a Markdown table, in reading order, with the text outside tables
around it. metadata["tables"] gives every table's offsets in full_text, its
pages, its document title line ("Table 2. ...") and the offsets of each row,
so TableSafeChunker can keep a table whole or split it by rows with the header
repeated.

How a pdfplumber table becomes a Markdown table:
  - Columns that are empty in every row are dropped (a numbered list drawn in a
    box comes back as a "table" with an empty second column).
  - A candidate needs 2 or more non-empty columns, and after the header at least
    one data row, at least half of them with 2 or more filled cells; anything
    else (page-number boxes, note boxes, a numbered list in a box) stays text.
  - Header rows: the first row, plus the following rows whose first cell is
    blank (sub-headers under merged cells, like "Temperature (deg C)" then
    "-25 | 25 | 85"); at most 4. A merged header cell is spread over the columns
    it covers by x-position, and the header rows are joined per column with
    " / ", so every column gets one self-contained header.
  - A table continued on the next page is merged: the last table on a page that
    ends in its bottom quarter, followed by a table at the top quarter of the next
    page, is one table when the first is header-only (its columns are mapped onto
    the continuation by x-position) or both have the same column count (a
    repeated header row is dropped).

Limits: only tables pdfplumber can see from ruling lines; the header is
guessed from position; text beside a table (multi-column layout) is placed after
it. Text comes from pdfplumber, not pypdf, so text outside tables is not
byte-identical to the baseline extractor's.
"""

import io
import re

from ingestion.ingestion_error_model import ERROR_EXTRACTION_FAILURE, ERROR_UNREADABLE_FILE
from ingestion.ingestion_stage_contracts import ExtractionStage
from ingestion.ingestion_text_extraction import (
    ExtractionError,
    _base_metadata,
    _read_bytes,
    normalize_text,
)

PAGE_SEPARATOR = "\n\n"
BLOCK_SEPARATOR = "\n\n"
MIN_COLUMNS = 2
MAX_HEADER_ROWS = 4
# A table ending below this share of the page height may continue on the next page,
# and one starting above (1 - this share) may be a continuation.
PAGE_EDGE_SHARE = 0.25
HEADER_JOINER = " / "
TITLE_PATTERN = re.compile(r"^Table\s+\d+[.:]?", re.IGNORECASE)
MAX_TITLE_CHARS = 200


def _clean_cell(value):
    """One line of plain text for a Markdown cell; None (a spanned cell) becomes ''."""
    if value is None:
        return ""
    text = normalize_text(str(value)).replace("\n", " ")
    return re.sub(r"\s+", " ", text).strip().replace("|", "\\|")


def _center(bbox):
    return (bbox[0] + bbox[2]) / 2.0


def _covering_text(texts, cells, x):
    """Text of the cell in this row whose x-range covers x, or '' (a cell spanned from above)."""
    for text, cell in zip(texts, cells):
        if cell is not None and cell[0] <= x <= cell[2]:
            return text
    return ""


class _RawTable(object):
    """One pdfplumber table on one page: cell texts and cell boxes, row by row."""

    def __init__(self, page_number, page_height, bbox, texts, cells):
        self.page_number = page_number
        self.page_height = page_height
        self.bbox = tuple(bbox)
        self.texts = [[_clean_cell(value) for value in row] for row in texts]
        self.cells = [list(row) for row in cells]
        width = max((len(row) for row in self.cells), default=0)
        for row in self.texts:
            row.extend([""] * (width - len(row)))
        for row in self.cells:
            row.extend([None] * (width - len(row)))
        self.width = width

    @property
    def top(self):
        return self.bbox[1]

    @property
    def bottom(self):
        return self.bbox[3]

    def column_centers(self):
        """x-center of each grid column, from its narrowest cell (a merged header cell is wider)."""
        centers = []
        for column in range(self.width):
            boxes = [row[column] for row in self.cells if row[column] is not None]
            box = min(boxes, key=lambda cell: cell[2] - cell[0]) if boxes else None
            centers.append(_center(box) if box is not None else None)
        return centers

    def filled_columns(self):
        return [c for c in range(self.width) if any(row[c] for row in self.texts)]

    def is_candidate(self):
        return len(self.filled_columns()) >= MIN_COLUMNS

    def header_row_count(self, first_row_is_header=True):
        """Leading header rows: row 0 (if asked) plus rows whose first cell is blank."""
        count = 1 if first_row_is_header else 0
        while count < min(len(self.texts), MAX_HEADER_ROWS):
            row = self.texts[count]
            if row and not row[0] and any(row):
                count += 1
            else:
                break
        return count

    def near_bottom(self):
        return self.bottom >= self.page_height * (1 - PAGE_EDGE_SHARE)

    def near_top(self):
        return self.top <= self.page_height * PAGE_EDGE_SHARE


class _LogicalTable(object):
    """A table as the reader sees it: one header and its rows, possibly over two pages."""

    def __init__(self, parts, header_rows, data_rows, columns):
        self.parts = parts  # [_RawTable], the first part holds the header
        self.header_rows = header_rows  # [(texts, cells, part)]
        self.data_rows = data_rows  # [(texts, page_number)]
        self.columns = columns  # [(grid column index, x-center)] of the part the rows come from
        self.title = ""

    @property
    def page_start(self):
        return self.parts[0].page_number

    @property
    def page_end(self):
        return self.parts[-1].page_number

    def header(self):
        """One header text per kept column: header rows joined top to bottom by x-position."""
        names = []
        for _column, x in self.columns:
            pieces = []
            for texts, cells, _part in self.header_rows:
                text = _covering_text(texts, cells, x) if x is not None else ""
                if text and (not pieces or pieces[-1] != text):
                    pieces.append(text)
            names.append(HEADER_JOINER.join(pieces))
        return names

    def body(self):
        rows = []
        for texts, page_number in self.data_rows:
            values = [texts[column] for column, _x in self.columns]
            if any(values):
                rows.append((values, page_number))
        return rows

    def is_table(self):
        """2+ columns, 1+ data row, and at least half the rows fill 2+ cells (a boxed list fills one)."""
        body = self.body()
        if len(self.columns) < MIN_COLUMNS or not body:
            return False
        filled = sum(1 for values, _page in body if sum(1 for value in values if value) >= 2)
        return filled * 2 >= len(body)


def _single(raw):
    """A logical table made of one page's table."""
    header_count = raw.header_row_count()
    header_rows = [(raw.texts[i], raw.cells[i], raw) for i in range(header_count)]
    data_rows = [(raw.texts[i], raw.page_number) for i in range(header_count, len(raw.texts))]
    centers = raw.column_centers()
    columns = [(c, centers[c]) for c in raw.filled_columns()]
    return _LogicalTable([raw], header_rows, data_rows, columns)


def _continue(previous, raw):
    """previous (ending a page) continued by raw (starting the next one), or None."""
    if not (previous.parts[-1].near_bottom() and raw.near_top()):
        return None
    first = previous.parts[0]
    if not previous.data_rows:
        # Header-only fragment: map its header rows onto the continuation's columns.
        extra = raw.header_row_count(first_row_is_header=False)
        header_rows = previous.header_rows + [(raw.texts[i], raw.cells[i], raw) for i in range(extra)]
        data_rows = [(raw.texts[i], raw.page_number) for i in range(extra, len(raw.texts))]
        centers = raw.column_centers()
        columns = [(c, centers[c]) for c in raw.filled_columns()]
        return _LogicalTable(previous.parts + [raw], header_rows, data_rows, columns)
    if raw.width != first.width:
        return None
    skip = 0
    if raw.texts and raw.texts[0] == first.texts[0]:
        skip = raw.header_row_count()  # the header was repeated on the new page
    data_rows = previous.data_rows + [(raw.texts[i], raw.page_number) for i in range(skip, len(raw.texts))]
    return _LogicalTable(previous.parts + [raw], previous.header_rows, data_rows, previous.columns)


def build_logical_tables(pages_raw):
    """[[_RawTable] per page, sorted by top] -> [_LogicalTable] that pass is_table(), in reading order."""
    tables = []
    previous = None  # the last table of the previous page, if it may continue
    for raws in pages_raw:
        page_tables = []
        for position, raw in enumerate(raws):
            merged = _continue(previous, raw) if position == 0 and previous is not None else None
            if merged is not None:
                if previous in tables:
                    tables.remove(previous)
                page_tables.append(merged)
            else:
                page_tables.append(_single(raw))
        for table in page_tables:
            if table.is_table() or not table.data_rows:
                tables.append(table)
        last = page_tables[-1] if page_tables else None
        previous = last if last is not None and last.parts[-1].near_bottom() else None
    # Header-only fragments were kept only so a next page could continue them.
    return [table for table in tables if table.is_table()]


def table_markdown_lines(header, rows):
    """(header line, separator line, [row lines]) of a Markdown table."""
    header_line = "| " + " | ".join(name or " " for name in header) + " |"
    separator = "| " + " | ".join("---" for _name in header) + " |"
    row_lines = ["| " + " | ".join(values) + " |" for values in rows]
    return header_line, separator, row_lines


def _find_title(band_text):
    """The document's own table title ("Table 2. Popcorn ...") at the end of the text above a table."""
    lines = [line.strip() for line in band_text.split("\n") if line.strip()]
    for index in range(len(lines) - 1, max(len(lines) - 4, -1), -1):
        if TITLE_PATTERN.match(lines[index]):
            title = " ".join(lines[index:])
            return title[:MAX_TITLE_CHARS].rstrip()
    return ""


def _inside(obj, boxes):
    if obj.get("object_type") != "char":
        return False
    x = (obj["x0"] + obj["x1"]) / 2.0
    y = (obj["top"] + obj["bottom"]) / 2.0
    return any(box[0] <= x <= box[2] and box[1] <= y <= box[3] for box in boxes)


def _band_text(page, boxes, top, bottom):
    """Text of the page between top and bottom, without the characters inside the table boxes."""
    top = max(0.0, top)
    bottom = min(float(page.height), bottom)
    if bottom - top < 1:
        return ""
    view = page.filter(lambda obj: not _inside(obj, boxes)) if boxes else page
    band = view.crop((0, top, float(page.width), bottom), strict=False)
    return normalize_text(band.extract_text() or "")


class TableAwarePdfExtractor(ExtractionStage):
    """
    pdfplumber extraction that keeps tables as Markdown (the Table Challenge method, F8).

    Same contract and metadata as PdfTextExtractor (page_count,
    empty_page_count, page_spans), plus:
      tables: [{start, end, header_end, page_start, page_end, title,
                column_count, row_count, row_spans: [{start, end, page}]}]
      table_count, table_char_count
    Offsets are [start, end) into full_text; header_end is where the header and
    separator lines end.
    """

    name = "pdf-pdfplumber-tables"

    def extract_text(self, file_path, file_type=".pdf"):
        # type: (str, str) -> dict
        try:
            import pdfplumber
        except ImportError:
            raise ExtractionError(
                ERROR_EXTRACTION_FAILURE,
                "Table-aware PDF support is not installed. Run: pip install -r requirements.txt",
            )

        raw_bytes = _read_bytes(file_path)
        try:
            pdf = pdfplumber.open(io.BytesIO(raw_bytes))
        except Exception as exc:  # pdfminer raises varied syntax, EOF and encryption errors
            if "encrypt" in type(exc).__name__.lower() or "password" in type(exc).__name__.lower():
                raise ExtractionError(ERROR_EXTRACTION_FAILURE, "Encrypted PDFs are not supported.")
            raise ExtractionError(ERROR_UNREADABLE_FILE, "Invalid or corrupt PDF: {0}".format(exc))
        try:
            return self._extract(pdf)
        finally:
            pdf.close()

    def _extract(self, pdf):
        pages = list(pdf.pages)
        pages_raw = []
        for page_number, page in enumerate(pages, start=1):
            try:
                found = page.find_tables()
                raws = []
                for table in found:
                    raw = _RawTable(page_number, float(page.height), table.bbox, table.extract(),
                                    [row.cells for row in table.rows])
                    if raw.is_candidate():
                        raws.append(raw)
            except ExtractionError:
                raise
            except Exception as exc:
                raise ExtractionError(
                    ERROR_EXTRACTION_FAILURE,
                    "Table detection failed on page {0}: {1}".format(page_number, exc),
                )
            pages_raw.append(sorted(raws, key=lambda raw: raw.top))

        tables = build_logical_tables(pages_raw)
        boxes_by_page = {}
        first_part = {}
        for table in tables:
            for part in table.parts:
                boxes_by_page.setdefault(part.page_number, []).append(part)
            first_part[id(table.parts[0])] = table

        text_parts = []
        page_spans = []
        table_meta = []
        cursor = 0
        empty_pages = 0
        for page_number, page in enumerate(pages, start=1):
            parts = sorted(boxes_by_page.get(page_number, []), key=lambda part: part.top)
            boxes = [part.bbox for part in parts]
            try:
                page_text, page_tables = self._page_text(page, parts, boxes, first_part)
            except ExtractionError:
                raise
            except Exception as exc:
                raise ExtractionError(
                    ERROR_EXTRACTION_FAILURE,
                    "Text extraction failed on page {0}: {1}".format(page_number, exc),
                )
            if not page_text:
                empty_pages += 1
            if text_parts:
                cursor += len(PAGE_SEPARATOR)
            page_spans.append({"page": page_number, "start": cursor, "end": cursor + len(page_text)})
            for meta in page_tables:
                table_meta.append(_shift(meta, cursor))
            text_parts.append(page_text)
            cursor += len(page_text)

        full_text = PAGE_SEPARATOR.join(text_parts)
        if pages and not full_text.strip():
            raise ExtractionError(
                ERROR_EXTRACTION_FAILURE,
                "PDF has no extractable text layer (likely scanned). OCR is not supported.",
            )
        metadata = _base_metadata(".pdf", self.name, full_text)
        metadata["page_count"] = len(pages)
        metadata["empty_page_count"] = empty_pages
        metadata["page_spans"] = page_spans
        metadata["tables"] = table_meta
        metadata["table_count"] = len(table_meta)
        metadata["table_char_count"] = sum(meta["end"] - meta["start"] for meta in table_meta)
        return {"full_text": full_text, "metadata": metadata}

    def _page_text(self, page, parts, boxes, first_part):
        """(page text, [table metadata with offsets into the page text]) for one page."""
        pieces = []  # (text, table or None)
        top = 0.0
        for part in parts:
            band = _band_text(page, boxes, top, part.top)
            table = first_part.get(id(part))
            if table is not None and not table.title:
                table.title = _find_title(band)
            if band:
                pieces.append((band, None))
            if table is not None:
                pieces.append((None, table))
            top = max(top, part.top)
        tail = _band_text(page, boxes, top, float(page.height))
        if tail:
            pieces.append((tail, None))

        out = []
        metas = []
        length = 0
        for text, table in pieces:
            if out:
                out.append(BLOCK_SEPARATOR)
                length += len(BLOCK_SEPARATOR)
            if table is None:
                out.append(text)
                length += len(text)
                continue
            header_line, separator, row_lines = table_markdown_lines(
                table.header(), [values for values, _page in table.body()]
            )
            start = length
            block = header_line + "\n" + separator
            header_end = start + len(block)
            row_spans = []
            for line, (_values, row_page) in zip(row_lines, table.body()):
                block += "\n"
                row_start = start + len(block)
                block += line
                row_spans.append({"start": row_start, "end": start + len(block), "page": row_page})
            out.append(block)
            length += len(block)
            metas.append({
                "start": start,
                "end": length,
                "header_end": header_end,
                "page_start": table.page_start,
                "page_end": table.page_end,
                "title": table.title,
                "column_count": len(table.columns),
                "row_count": len(row_spans),
                "row_spans": row_spans,
            })
        return "".join(out), metas


def _shift(meta, offset):
    shifted = dict(meta)
    for key in ("start", "end", "header_end"):
        shifted[key] = meta[key] + offset
    shifted["row_spans"] = [
        {"start": span["start"] + offset, "end": span["end"] + offset, "page": span["page"]}
        for span in meta["row_spans"]
    ]
    return shifted
