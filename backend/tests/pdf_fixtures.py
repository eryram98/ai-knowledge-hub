"""Shared test fixture: build minimal text-layer PDFs without extra dependencies."""

try:
    import pypdf  # noqa: F401
    HAS_PYPDF = True
except ImportError:
    HAS_PYPDF = False

try:
    import pdfplumber  # noqa: F401
    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False


PAGE_HEIGHT = 792
TABLE_X = 72
COLUMN_WIDTH = 150
ROW_HEIGHT = 20


def _escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(page_texts):
    """Build a minimal valid PDF whose pages carry the given text (empty string = blank page)."""
    contents = []
    for text in page_texts:
        ops = b""
        if text:
            ops = "BT /F1 12 Tf 72 720 Td ({0}) Tj ET".format(_escape(text)).encode("latin-1")
        contents.append(ops)
    return _pdf_from_contents(contents)


def text_item(top, text):
    """A line of 10 pt text whose top is `top` points from the top of the page."""
    return ("text", top, text)


def table_item(top, rows):
    """A ruled table (every cell boxed) starting `top` points from the top of the page."""
    return ("table", top, rows)


def _page_ops(items):
    ops = ["0.5 w"]
    for item in items:
        if item[0] == "text":
            _kind, top, text = item
            ops.append("BT /F1 10 Tf {0} {1} Td ({2}) Tj ET".format(TABLE_X, PAGE_HEIGHT - top - 10, _escape(text)))
            continue
        _kind, top, rows = item
        columns = max(len(row) for row in rows)
        right = TABLE_X + columns * COLUMN_WIDTH
        bottom = top + len(rows) * ROW_HEIGHT
        for index in range(len(rows) + 1):
            y = PAGE_HEIGHT - (top + index * ROW_HEIGHT)
            ops.append("{0} {1} m {2} {1} l S".format(TABLE_X, y, right))
        for index in range(columns + 1):
            x = TABLE_X + index * COLUMN_WIDTH
            ops.append("{0} {1} m {0} {2} l S".format(x, PAGE_HEIGHT - top, PAGE_HEIGHT - bottom))
        for row_index, row in enumerate(rows):
            for column, value in enumerate(row):
                if value:
                    ops.append("BT /F1 10 Tf {0} {1} Td ({2}) Tj ET".format(
                        TABLE_X + column * COLUMN_WIDTH + 4,
                        PAGE_HEIGHT - (top + row_index * ROW_HEIGHT) - 14, _escape(value)))
    return "\n".join(ops).encode("latin-1")


def build_layout_pdf(pages):
    """Build a PDF from pages of text_item and table_item entries (pdfplumber can see the tables)."""
    return _pdf_from_contents([_page_ops(items) for items in pages])


def _pdf_from_contents(contents):
    objects = {1: b"<< /Type /Catalog /Pages 2 0 R >>", 3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    kids = []
    next_id = 4
    for ops in contents:
        page_id, content_id = next_id, next_id + 1
        next_id += 2
        kids.append(page_id)
        objects[content_id] = b"<< /Length " + str(len(ops)).encode() + b" >>\nstream\n" + ops + b"\nendstream"
        objects[page_id] = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            "/Resources << /Font << /F1 3 0 R >> >> /Contents {0} 0 R >>".format(content_id).encode()
        )
    objects[2] = "<< /Type /Pages /Kids [{0}] /Count {1} >>".format(
        " ".join("{0} 0 R".format(k) for k in kids), len(kids)
    ).encode()

    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for obj_id in sorted(objects):
        offsets[obj_id] = len(out)
        out += "{0} 0 obj\n".format(obj_id).encode() + objects[obj_id] + b"\nendobj\n"
    xref_at = len(out)
    size = max(objects) + 1
    out += "xref\n0 {0}\n0000000000 65535 f \n".format(size).encode()
    for obj_id in range(1, size):
        out += "{0:010d} 00000 n \n".format(offsets[obj_id]).encode()
    out += "trailer\n<< /Size {0} /Root 1 0 R >>\nstartxref\n{1}\n%%EOF\n".format(size, xref_at).encode()
    return bytes(out)
