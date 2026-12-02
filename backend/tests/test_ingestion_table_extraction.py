"""TableAwarePdfExtractor and the table-building rules (F8, the Table Challenge)."""

import os
import sys
import tempfile
import unittest

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(CURRENT_DIR), "app")
for path in (APP_DIR, CURRENT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from pdf_fixtures import HAS_PDFPLUMBER, build_layout_pdf, build_pdf, table_item, text_item

from ingestion.ingestion_error_model import ERROR_EXTRACTION_FAILURE, ERROR_UNREADABLE_FILE
from ingestion.ingestion_table_extraction import (
    TableAwarePdfExtractor,
    _find_title,
    _RawTable,
    build_logical_tables,
    table_markdown_lines,
)
from ingestion.ingestion_text_extraction import ExtractionError, TextExtractionDispatcher

APPROVALS = [["Purpose", "Approver"], ["Criminal investigation", "UTD Attorney"], ["HR investigation", "VP HR"]]


def raw(page, top, bottom, texts, cells, height=842.0):
    return _RawTable(page, height, (71, top, 377, bottom), texts, cells)


def grid_cells(columns, rows, x0=71, width=50):
    """Every cell its own box."""
    return [[(x0 + c * width, 0, x0 + (c + 1) * width, 0) for c in range(columns)] for _ in range(rows)]


class ExtractorTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, content):
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as handle:
            handle.write(content)
        return path

    def extract(self, pages):
        return TableAwarePdfExtractor().extract_text(self.write("doc.pdf", build_layout_pdf(pages)))


@unittest.skipUnless(HAS_PDFPLUMBER, "pdfplumber not installed")
class TestTablesFound(ExtractorTestCase):
    def test_table_becomes_markdown_between_the_text_around_it(self):
        result = self.extract([[
            text_item(72, "Intro paragraph about approvals."),
            table_item(140, APPROVALS),
            text_item(260, "After the table."),
        ]])
        text, metadata = result["full_text"], result["metadata"]
        self.assertEqual(metadata["extractor"], "pdf-pdfplumber-tables")
        self.assertEqual(metadata["table_count"], 1)
        table = metadata["tables"][0]
        block = text[table["start"]:table["end"]]
        self.assertEqual(block, "\n".join([
            "| Purpose | Approver |", "| --- | --- |",
            "| Criminal investigation | UTD Attorney |", "| HR investigation | VP HR |",
        ]))
        self.assertLess(text.index("Intro paragraph"), table["start"])
        self.assertGreater(text.index("After the table."), table["end"])
        self.assertEqual(text.count("Criminal investigation"), 1)  # table text is not repeated as plain text
        self.assertEqual(text[table["start"]:table["header_end"]], "| Purpose | Approver |\n| --- | --- |")
        self.assertEqual([text[s["start"]:s["end"]] for s in table["row_spans"]],
                         ["| Criminal investigation | UTD Attorney |", "| HR investigation | VP HR |"])
        self.assertEqual([s["page"] for s in table["row_spans"]], [1, 1])
        self.assertEqual((table["page_start"], table["page_end"], table["column_count"], table["row_count"]),
                         (1, 1, 2, 2))
        self.assertEqual(metadata["table_char_count"], table["end"] - table["start"])

    def test_document_title_line_above_the_table_is_kept(self):
        result = self.extract([[text_item(110, "Table 3. Approvals by purpose"), table_item(130, APPROVALS)]])
        self.assertEqual(result["metadata"]["tables"][0]["title"], "Table 3. Approvals by purpose")

    def test_page_metadata_matches_the_baseline_shape(self):
        result = self.extract([[text_item(72, "Page one.")], [table_item(100, APPROVALS)], []])
        metadata = result["metadata"]
        self.assertEqual(metadata["page_count"], 3)
        self.assertEqual(metadata["empty_page_count"], 1)
        spans = metadata["page_spans"]
        self.assertEqual([span["page"] for span in spans], [1, 2, 3])
        self.assertEqual(result["full_text"][spans[0]["start"]:spans[0]["end"]], "Page one.")
        table = metadata["tables"][0]
        self.assertEqual((table["page_start"], spans[1]["start"]), (2, table["start"]))
        self.assertEqual(spans[2]["start"], spans[2]["end"])

    def test_two_tables_on_one_page_keep_their_order(self):
        result = self.extract([[
            table_item(100, [["Pin", "Use"], ["GP0", "UART TX"]]),
            text_item(200, "Between."),
            table_item(260, [["Mode", "Current"], ["Sleep", "1.3 mA"]]),
        ]])
        tables = result["metadata"]["tables"]
        self.assertEqual(len(tables), 2)
        self.assertLess(tables[0]["end"], result["full_text"].index("Between."))
        self.assertLess(result["full_text"].index("Between."), tables[1]["start"])

    def test_dispatcher_accepts_it_for_pdf(self):
        dispatcher = TextExtractionDispatcher()
        dispatcher.register(".pdf", TableAwarePdfExtractor())
        path = self.write("doc.pdf", build_layout_pdf([[table_item(100, APPROVALS)]]))
        self.assertEqual(dispatcher.extract_text(path, ".PDF")["metadata"]["table_count"], 1)


@unittest.skipUnless(HAS_PDFPLUMBER, "pdfplumber not installed")
class TestNoTables(ExtractorTestCase):
    def test_plain_text_pdf_has_no_tables(self):
        result = TableAwarePdfExtractor().extract_text(self.write("plain.pdf", build_pdf(["Hello world", "Second"])))
        self.assertEqual(result["full_text"], "Hello world\n\nSecond")
        self.assertEqual(result["metadata"]["tables"], [])
        self.assertEqual((result["metadata"]["table_count"], result["metadata"]["table_char_count"]), (0, 0))

    def test_single_row_or_single_column_boxes_stay_text(self):
        result = self.extract([[
            table_item(100, [["Note", "Read the manual first."]]),  # a header and nothing else
            table_item(200, [["Only one column"], ["second line"]]),
        ]])
        self.assertEqual(result["metadata"]["tables"], [])
        self.assertIn("Read the manual first.", result["full_text"])
        self.assertIn("second line", result["full_text"])

    def test_boxed_list_with_mostly_one_filled_cell_stays_text(self):
        result = self.extract([[table_item(100, [
            ["1. Submit the request.", ""], ["2. ISO verifies it.", ""], ["3. ISO opens a ticket.", "x"],
            ["4. ISO closes it.", ""],
        ])]])  # 1 of 3 rows after the header fills 2 cells: under half
        self.assertEqual(result["metadata"]["tables"], [])
        self.assertIn("2. ISO verifies it.", result["full_text"])


@unittest.skipUnless(HAS_PDFPLUMBER, "pdfplumber not installed")
class TestTableAcrossPages(ExtractorTestCase):
    def test_header_at_page_bottom_and_rows_on_next_page_are_one_table(self):
        result = self.extract([
            [text_item(72, "Power figures."), table_item(700, [["Board", "Current (mA)"]])],
            [table_item(60, [["1", "90.3"], ["2", "95.5"]]), text_item(200, "Next section.")],
        ])
        tables = result["metadata"]["tables"]
        self.assertEqual(len(tables), 1)
        table = tables[0]
        self.assertEqual((table["page_start"], table["page_end"]), (1, 2))
        text = result["full_text"]
        self.assertEqual(text[table["start"]:table["end"]],
                         "| Board | Current (mA) |\n| --- | --- |\n| 1 | 90.3 |\n| 2 | 95.5 |")
        self.assertEqual([span["page"] for span in table["row_spans"]], [2, 2])
        self.assertEqual(text.count("Board"), 1)

    def test_rows_continued_with_a_repeated_header_are_merged_once(self):
        header = ["Board", "Current (mA)"]
        result = self.extract([
            [table_item(680, [header, ["1", "90.3"], ["2", "91.2"]])],
            [table_item(60, [header, ["3", "90.8"], ["Mean", "90.8"]])],
        ])
        tables = result["metadata"]["tables"]
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]["row_count"], 4)
        self.assertEqual([span["page"] for span in tables[0]["row_spans"]], [1, 1, 2, 2])
        self.assertEqual(result["full_text"].count("| Board |"), 1)

    def test_tables_far_from_the_page_break_are_not_merged(self):
        result = self.extract([
            [table_item(300, [["Board", "Current"], ["1", "90.3"]])],
            [table_item(400, [["Pin", "Use"], ["GP0", "TX"]])],
        ])
        self.assertEqual(len(result["metadata"]["tables"]), 2)


class TestBuildLogicalTables(unittest.TestCase):
    """The header and merge rules on synthetic pdfplumber output (shapes taken from pico-datasheet.pdf)."""

    def test_merged_header_cells_spread_over_their_columns(self):
        # Row 0: "Average" spans columns 1-2; row 1 is a sub-header (blank first cell).
        cells = [
            [(71, 0, 120, 0), (120, 0, 220, 0), None],
            [None, (120, 0, 170, 0), (170, 0, 220, 0)],
            [(71, 0, 120, 0), (120, 0, 170, 0), (170, 0, 220, 0)],
        ]
        texts = [["Pico board", "Average (mA)", None], [None, "25", "85"], ["1", "83.4", "87.3"]]
        tables = build_logical_tables([[raw(13, 300, 400, texts, cells)]])
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0].header(), ["Pico board", "Average (mA) / 25", "Average (mA) / 85"])
        self.assertEqual([values for values, _page in tables[0].body()], [["1", "83.4", "87.3"]])

    def test_header_only_fragment_maps_onto_a_wider_continuation(self):
        # q10's shape: 3 header columns on page 14, 5 columns of rows on page 15.
        header = raw(14, 715, 747, [["Pico board", "Average", "Maximum"]],
                     [[(71, 0, 120, 0), (120, 0, 220, 0), (220, 0, 320, 0)]])
        body_cells = [[(71, 0, 120, 0), (120, 0, 170, 0), (170, 0, 220, 0), (220, 0, 270, 0), (270, 0, 320, 0)]] * 3
        body = raw(15, 79, 157, [["", "25", "85", "25", "85"], ["1", "89.3", "90.7", "94.5", "95.6"],
                                 ["2", "87.1", "90.6", "91.0", "95.5"]], body_cells)
        tables = build_logical_tables([[header], [body]])
        self.assertEqual(len(tables), 1)
        table = tables[0]
        self.assertEqual((table.page_start, table.page_end), (14, 15))
        self.assertEqual(table.header(), ["Pico board", "Average / 25", "Average / 85", "Maximum / 25",
                                          "Maximum / 85"])
        self.assertEqual([page for _values, page in table.body()], [15, 15])

    def test_header_only_fragment_without_continuation_is_dropped(self):
        header = raw(14, 715, 747, [["Pico board", "Average"]], grid_cells(2, 1))
        self.assertEqual(build_logical_tables([[header], []]), [])

    def test_page_number_box_is_not_a_candidate(self):
        footer = raw(1, 738, 765, [["", None, None], ["", "1", ""], ["", None, None]],
                     [[(517, 0, 541, 0), None, None], [(517, 0, 523, 0), (523, 0, 535, 0), (535, 0, 541, 0)],
                      [(517, 0, 541, 0), None, None]])
        self.assertFalse(footer.is_candidate())

    def test_empty_columns_are_dropped(self):
        table = raw(2, 100, 200, [["Pin", None, "Use"], ["GP0", None, "TX"]], grid_cells(3, 2))
        logical = build_logical_tables([[table]])[0]
        self.assertEqual(logical.header(), ["Pin", "Use"])

    def test_cell_text_is_one_markdown_safe_line(self):
        table = raw(1, 100, 200, [["Authorized\napprover", "Note"], ["UTD  Attorney", "a|b"]], grid_cells(2, 2))
        logical = build_logical_tables([[table]])[0]
        header_line, separator, rows = table_markdown_lines(logical.header(), [v for v, _p in logical.body()])
        self.assertEqual(header_line, "| Authorized approver | Note |")
        self.assertEqual(separator, "| --- | --- |")
        self.assertEqual(rows, ["| UTD Attorney | a\\|b |"])

    def test_title_finder(self):
        self.assertEqual(_find_title("Text.\nTable 2.\nPopcorn on the VGA board"), "Table 2. Popcorn on the VGA board")
        self.assertEqual(_find_title("Table 1. Old title\nmore text\nand more\nand more"), "")
        self.assertEqual(_find_title("No title here"), "")


@unittest.skipUnless(HAS_PDFPLUMBER, "pdfplumber not installed")
class TestErrors(ExtractorTestCase):
    def assert_code(self, path, code):
        with self.assertRaises(ExtractionError) as caught:
            TableAwarePdfExtractor().extract_text(path)
        self.assertEqual(caught.exception.error_code, code)

    def test_missing_file_is_unreadable(self):
        self.assert_code(os.path.join(self.tmp.name, "missing.pdf"), ERROR_UNREADABLE_FILE)

    def test_corrupt_pdf_is_unreadable(self):
        self.assert_code(self.write("bad.pdf", b"not a pdf at all"), ERROR_UNREADABLE_FILE)

    def test_pdf_without_text_is_an_extraction_failure(self):
        self.assert_code(self.write("blank.pdf", build_pdf(["", ""])), ERROR_EXTRACTION_FAILURE)


if __name__ == "__main__":
    unittest.main()
