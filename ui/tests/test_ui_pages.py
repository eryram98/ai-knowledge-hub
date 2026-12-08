"""The app's views and pages through Streamlit's AppTest, with the API client patched to a fake."""

import json
import logging
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from streamlit import dataframe_util
from streamlit.testing.v1 import AppTest

import ui_api_client
import ui_format
import ui_messages
import ui_view
from ui_api_client import KIND_BUSY, KIND_CONNECTION, ApiClientError
from ui_fakes import KBS, FakeClient, ask_result, document, figures, judge_result, strategy, usage_result

UI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_PATH = os.path.join(UI_DIR, "app.py")
DOCUMENTS_PATH = os.path.join(UI_DIR, "views", "documents.py")
ASK_PATH = os.path.join(UI_DIR, "views", "ask.py")
OPERATIONS_PATH = os.path.join(UI_DIR, "views", "operations.py")
LIBRARY_PATH = os.path.join(UI_DIR, "views", "library.py")
ADMIN = {ui_view.VIEW_KEY: ui_view.ADMIN}
TIMEOUT_SECONDS = 30

# AppTest runs pages without a browser session; Streamlit warns about that on every run.
logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context").setLevel(logging.ERROR)


def all_text(at):
    """Every markdown, caption, alert and expander label on the page, joined."""
    parts = []
    for elements in (at.markdown, at.caption, at.info, at.warning, at.error, at.subheader, at.title):
        parts.extend(str(element.value) for element in elements)
    parts.extend(expander.label for expander in at.expander)
    return "\n".join(parts)


def in_page_order(node):
    """The value of every element under node, top to bottom as the page shows them."""
    children = getattr(node, "children", None)
    if not children:
        value = getattr(node, "value", None)
        return [str(value)] if value is not None else []
    values = []
    for key in sorted(children):
        values.extend(in_page_order(children[key]))
    return values


def dataframe_rows(at, index):
    return at.dataframe[index].value.to_dict("records")


class PageTestCase(unittest.TestCase):
    def run_page(self, path, client, session_state=None):
        patcher = mock.patch.object(ui_api_client, "get_client", return_value=client)
        patcher.start()
        self.addCleanup(patcher.stop)
        at = AppTest.from_file(path, default_timeout=TIMEOUT_SECONDS)
        for key, value in (session_state or {}).items():
            at.session_state[key] = value
        at.run()
        self.assertFalse(at.exception, [getattr(e, "value", e) for e in at.exception])
        return at


class AppEntryTest(PageTestCase):
    def titles(self, at):
        return [title.value for title in at.title]

    def test_app_opens_the_customer_library_without_an_api_link(self):
        at = self.run_page(APP_PATH, FakeClient())
        self.assertEqual(at.session_state[ui_view.VIEW_KEY], ui_view.CUSTOMER)
        self.assertEqual(at.segmented_control(key=ui_view.VIEW_KEY).value, ui_view.CUSTOMER)
        self.assertIn("Library", self.titles(at))
        self.assertNotIn("API", "\n".join(caption.value for caption in at.sidebar.caption))
        self.assertIn("not security", at.segmented_control(key=ui_view.VIEW_KEY).help)

    def test_customer_view_has_library_and_ask_only(self):
        at = self.run_page(APP_PATH, FakeClient())
        at.switch_page("views/ask.py").run()
        self.assertFalse(at.exception)
        self.assertIn("Ask", self.titles(at))
        for admin_page in ("views/documents.py", "views/operations.py"):
            with self.subTest(page=admin_page), self.assertRaises(ValueError):
                at.switch_page(admin_page)

    def test_switching_to_admin_opens_ask_and_the_admin_pages(self):
        client = FakeClient(usage_response=usage_result())
        at = self.run_page(APP_PATH, client)
        at.segmented_control(key=ui_view.VIEW_KEY).set_value(ui_view.ADMIN).run()
        self.assertFalse(at.exception, [getattr(e, "value", e) for e in at.exception])
        self.assertIn("Ask", self.titles(at))
        at.switch_page("views/documents.py").run()
        self.assertIn("Documents", self.titles(at))
        at.switch_page("views/operations.py").run()
        self.assertFalse(at.exception, [getattr(e, "value", e) for e in at.exception])
        self.assertIn("Operations", self.titles(at))
        self.assertEqual(at.session_state[ui_view.VIEW_KEY], ui_view.ADMIN)  # kept across page switches
        with self.assertRaises(ValueError):
            at.switch_page("views/library.py")

    def test_switching_back_to_customer_returns_to_the_library(self):
        at = self.run_page(APP_PATH, FakeClient(), session_state=ADMIN)
        self.assertIn("Ask", self.titles(at))
        at.segmented_control(key=ui_view.VIEW_KEY).set_value(ui_view.CUSTOMER).run()
        self.assertFalse(at.exception)
        self.assertIn("Library", self.titles(at))



class LibraryPageTest(PageTestCase):
    def library(self):
        return {
            "it_policies": [
                document("policy.pdf", "success", provenance={"age_days": 3, "stale": False,
                                                              "source_url": "https://policies.example/policy.pdf"}),
                document("scan.pdf", "failed", "empty_content", "Extracted text is empty"),
                document("new.pdf", "queued"),
            ],
            "hw_datasheets": [
                document("pico.pdf", "success", kb_id="hw_datasheets", provenance={"age_days": 214, "stale": True}),
                document("pico-w.pdf", "success", kb_id="hw_datasheets", provenance={"age_days": 0, "stale": False}),
            ],
        }

    def test_each_enabled_kb_lists_its_ready_documents_in_plain_words(self):
        at = self.run_page(LIBRARY_PATH, FakeClient(documents=self.library()))
        self.assertEqual([subheader.value for subheader in at.subheader], ["IT policies", "Hardware datasheets"])
        text = all_text(at)
        self.assertIn("University IT policies and procedures.", text)
        self.assertIn("Public hardware datasheets.", text)
        lists = [m.value for m in at.markdown if m.value.startswith("- ")]
        self.assertEqual(lists, [
            # only the ready file: not the failed or the queued one
            "- **policy.pdf** · :gray[Updated 3 days ago] · [Source](https://policies.example/policy.pdf)",
            # newest first, no stale flag, no link without a URL
            "- **pico-w.pdf** · :gray[Updated today]\n- **pico.pdf** · :gray[Updated 214 days ago]",
        ])
        for technical in ("Ready", "Failed", "Queued", "empty_content", "stale", "Chunk", "UTC"):
            self.assertNotIn(technical, text)
        self.assertEqual([], list(at.dataframe))
        self.assertEqual([], list(at.button))
        self.assertEqual([], list(at.get("file_uploader")))

    def test_disabled_kb_is_hidden(self):
        kbs = [dict(KBS[0]), dict(KBS[1], enabled=False)]
        client = FakeClient(kbs=kbs, documents=self.library())
        at = self.run_page(LIBRARY_PATH, client)
        self.assertEqual([subheader.value for subheader in at.subheader], ["IT policies"])
        self.assertNotIn(("list_documents", "hw_datasheets"), client.calls)
        self.assertNotIn("pico.pdf", all_text(at))

    def test_empty_states(self):
        at = self.run_page(LIBRARY_PATH, FakeClient(documents={"it_policies": [document("new.pdf", "queued")]}))
        self.assertEqual(all_text(at).count("No documents yet."), 2)
        kbs = [dict(kb, enabled=False) for kb in KBS]
        at = self.run_page(LIBRARY_PATH, FakeClient(kbs=kbs))
        self.assertIn("No knowledge bases are available right now.", all_text(at))

    def test_api_down_shows_the_error(self):
        error = ApiClientError(KIND_CONNECTION, "Can't reach the API at http://127.0.0.1:8000.")
        at = self.run_page(LIBRARY_PATH, FakeClient(errors={"list_kbs": error}))
        self.assertIn("uvicorn", "\n".join(e.value for e in at.error))


class DocumentsPageTest(PageTestCase):
    def test_kb_overview_and_picker_show_names_and_descriptions(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient())
        overview = dataframe_rows(at, 0)
        self.assertEqual([row["Knowledge base"] for row in overview], ["IT policies", "Hardware datasheets"])
        self.assertEqual(overview[0]["Failed"], 1)
        self.assertEqual(overview[1]["Queued"], 1)
        picker = at.selectbox(key="docs_kb_id")
        self.assertEqual(picker.value, "it_policies")
        self.assertEqual(picker.format_func("hw_datasheets"), "Hardware datasheets")
        self.assertEqual(overview[0]["Description"], "University IT policies and procedures.")
        self.assertNotIn("Searchable", overview[0])  # the switches live on the Operations page

    def test_status_table_shows_plain_language_failures(self):
        client = FakeClient(documents=[
            document("ok.pdf", "success"),
            document("scan.pdf", "failed", "empty_content", "Extracted text is empty"),
            document("old.pdf", "failed", "internal_failure", "interrupted by server restart"),
        ])
        at = self.run_page(DOCUMENTS_PATH, client)
        rows = dataframe_rows(at, 1)
        self.assertEqual([row["File"] for row in rows], ["ok.pdf", "scan.pdf", "old.pdf"])
        self.assertEqual(rows[0]["Status"], ui_messages.status_label("success"))
        self.assertEqual(rows[0]["Problem"], "")
        self.assertEqual(rows[1]["Problem"], ui_messages.ERROR_TEXT["empty_content"])
        self.assertIn("Upload the file again", rows[2]["Problem"])
        self.assertNotIn("Code", rows[1])  # the plain-language Problem replaces the raw code
        # Not ingested, so "Last updated" is the local time of the last status change.
        self.assertEqual(rows[0]["Last updated"], ui_format.local_time("2026-10-22T10:00:05Z"))
        self.assertIn(("list_documents", "it_policies"), client.calls)

    def test_status_table_has_no_problem_column_when_nothing_failed(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient(documents=[document("ok.pdf", "success"),
                                                                 document("new.pdf", "queued")]))
        rows = dataframe_rows(at, 1)
        self.assertEqual(set(rows[0]), {"File", "Status", "Last updated", "Source"})

    def test_strategy_table_shows_applied_and_recommended_strategy_with_reason(self):
        client = FakeClient(documents=[
            document("Process_UserData.pdf", "success", strategy=strategy()),
            document("pico-w.pdf", "success", strategy=strategy(
                recommended="baseline", reason="Only 2 small tables (1% of the text).", tables=2, share=0.009,
                chunks=40, table_chunks=2)),
            document("new.pdf", "queued"),
        ])
        at = self.run_page(DOCUMENTS_PATH, client)
        # The Advice cells (chips) come back as arrays.
        rows = [dict(row, Advice=list(row["Advice"])) for row in dataframe_rows(at, 2)]
        self.assertEqual([row["File"] for row in rows], ["Process_UserData.pdf", "pico-w.pdf"])  # queued: no row
        self.assertEqual(rows[0], {
            "File": "Process_UserData.pdf", "Applied strategy": "Table-aware", "Recommended strategy": "Table-aware",
            "Advice": [], "Reason": "1 table holds 32% of the text.", "Pages": 2, "Tables": 1,
            "Table text %": 31.7, "Chunks": 6, "Table chunks": 2,
        })
        self.assertEqual((rows[1]["Applied strategy"], rows[1]["Recommended strategy"], rows[1]["Advice"]),
                         ("Table-aware", "Baseline (fixed-size)", ["Differs"]))  # the "Differs" chip
        self.assertIn("Chunking strategy", all_text(at))
        self.assertEqual(len(dataframe_rows(at, 1)), 3)  # the status table still lists every document

    def test_status_table_shows_ingested_time_age_stale_flag_and_source(self):
        client = FakeClient(documents=[
            document("pico.pdf", "success", provenance={
                "source_url": "https://datasheets.example/pico.pdf", "ingested_at": "2026-05-01T10:00:00Z",
                "age_days": 214, "stale": True}),
            document("policy.pdf", "success", provenance={"ingested_at": "2026-12-01T10:00:00Z", "age_days": 1,
                                                          "stale": False}),
            document("new.pdf", "queued"),
        ])
        at = self.run_page(DOCUMENTS_PATH, client)
        rows = dataframe_rows(at, 1)
        self.assertEqual([row["Last updated"] for row in rows],
                         ["214 days ago (stale)", "Yesterday", ui_format.local_time("2026-10-22T10:00:05Z")])
        self.assertEqual(rows[0]["Source"], "https://datasheets.example/pico.pdf")
        self.assertNotIsInstance(rows[1]["Source"], str)  # no URL (pandas shows the null as NaN)
        self.assertIn("Stale: ingested longer ago than FRESHNESS_STALE_DAYS", all_text(at))

    def test_kb_overview_says_which_kbs_are_disabled(self):
        kbs = [dict(KBS[0]), dict(KBS[1], enabled=False)]
        at = self.run_page(DOCUMENTS_PATH, FakeClient(kbs=kbs))
        self.assertEqual([row["Knowledge base"] for row in dataframe_rows(at, 0)],
                         ["IT policies", "Hardware datasheets (switched off)"])

    def test_strategy_table_is_hidden_until_a_document_is_processed(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient(documents=[document("new.pdf", "queued")]))
        self.assertEqual(len(at.dataframe), 2)  # KB overview and status table only
        self.assertNotIn("Chunking strategy", all_text(at))

    def test_failed_analysis_shows_not_available(self):
        failed = dict(strategy(), recommended_strategy=None, recommendation_reason="Structure analysis failed: boom",
                      structure=None)
        at = self.run_page(DOCUMENTS_PATH, FakeClient(documents=[document("a.pdf", "success", strategy=failed)]))
        row = dataframe_rows(at, 2)[0]
        self.assertEqual((row["Recommended strategy"], row["Reason"]),
                         ("Not available", "Structure analysis failed: boom"))
        self.assertIsNone(row["Tables"])

    def test_polling_is_on_while_a_document_is_queued(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient(documents=[document("new.pdf", "queued")]))
        self.assertTrue(at.session_state["docs_polling"])
        self.assertIn("Refreshing every 2 s", all_text(at))

    def test_polling_turns_off_when_everything_is_terminal(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient(documents=[document("done.pdf", "success")]),
                           session_state={"docs_polling": True})
        self.assertFalse(at.session_state["docs_polling"])
        self.assertNotIn("Refreshing every", all_text(at))

    def test_upload_and_delete_sit_in_one_collapsed_manage_section(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient(documents=[document("a.pdf", "success")]))
        self.assertEqual([expander.label for expander in at.expander], ["Manage documents"])
        self.assertFalse(at.expander[0].proto.expanded)
        self.assertEqual([tab.label for tab in at.tabs], ["Upload", "Delete"])
        self.assertEqual(len(at.tabs[0].get("file_uploader")), 1)
        self.assertIn("Delete document", [button.label for button in at.tabs[1].button])

    def test_empty_kb_has_an_empty_state(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient())
        self.assertIn("No documents in this knowledge base yet", all_text(at))

    def test_upload_shows_per_file_results_and_starts_polling(self):
        upload_response = {"files": [
            {"status": "accepted", "document_id": "d1", "metadata": {"original_filename": "a.txt"}, "error": None},
            {"status": "rejected", "document_id": None, "metadata": {"original_filename": "b.txt"},
             "error": {"code": "unreadable_file", "message": "File could not be read."}},
        ], "errors": []}
        client = FakeClient(upload_response=upload_response)
        at = self.run_page(DOCUMENTS_PATH, client)
        client.documents = [document("a.txt", "queued")]
        at.file_uploader[0].set_value([("a.txt", b"alpha", "text/plain"), ("b.txt", b"", "text/plain")])
        at.button[0].click()
        at.run()
        self.assertFalse(at.exception)
        upload_calls = [call for call in client.calls if call[0] == "upload"]
        self.assertEqual(len(upload_calls), 1)
        self.assertEqual(upload_calls[0][1], "it_policies")
        self.assertEqual([name for name, _content, _mime in upload_calls[0][2]], ["a.txt", "b.txt"])
        results = at.session_state["docs_upload_result"]["rows"]
        self.assertEqual([row["Result"] for row in results], ["Accepted", "Rejected"])
        self.assertEqual(results[1]["Reason"], ui_messages.ERROR_TEXT["unreadable_file"])
        self.assertIn("Last upload to IT policies", all_text(at))
        self.assertTrue(at.session_state["docs_polling"])

    def test_upload_without_files_warns(self):
        client = FakeClient()
        at = self.run_page(DOCUMENTS_PATH, client)
        at.button[0].click()
        at.run()
        self.assertIn("Choose at least one file first.", all_text(at))
        self.assertNotIn("upload", [call[0] for call in client.calls])

    def test_request_level_upload_error_is_shown(self):
        error = ApiClientError("api", "Upload batch exceeds the limit.", code="batch_limit_exceeded")
        at = self.run_page(DOCUMENTS_PATH, FakeClient(errors={"upload": error}))
        at.file_uploader[0].set_value(("a.txt", b"alpha", "text/plain"))
        at.button[0].click()
        at.run()
        self.assertIn(ui_messages.ERROR_TEXT["batch_limit_exceeded"], all_text(at))

    def delete_button(self, at):
        return next(button for button in at.button if button.label == "Delete document")

    def test_delete_needs_the_confirmation_then_calls_the_api(self):
        client = FakeClient(documents=[document("a.pdf", "success"), document("b.pdf", "success")])
        at = self.run_page(DOCUMENTS_PATH, client)
        self.assertTrue(self.delete_button(at).disabled)
        self.assertEqual(at.selectbox[1].options[0],
                         "a.pdf (Ready, uploaded {0})".format(ui_format.local_time("2026-10-22T10:00:00Z")))
        at.selectbox[1].select("doc-b.pdf")
        at.run()
        at.checkbox[0].check()
        at.run()
        self.assertFalse(self.delete_button(at).disabled)
        self.assertNotIn("delete_document", [call[0] for call in client.calls])
        self.delete_button(at).click()
        at.run()
        self.assertFalse(at.exception)
        self.assertIn(("delete_document", "it_policies", "doc-b.pdf"), client.calls)
        self.assertIn("Deleted b.pdf.", [success.value for success in at.success])
        self.assertFalse(at.checkbox[0].value)
        self.assertTrue(self.delete_button(at).disabled)
        self.assertEqual(at.selectbox[1].options, [at.selectbox[1].options[0]])

    def test_queued_or_processing_document_cannot_be_deleted(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient(documents=[document("a.pdf", "processing")]))
        self.assertIn("still processing", all_text(at))
        self.assertTrue(at.checkbox[0].disabled)
        self.assertTrue(self.delete_button(at).disabled)

    def test_nothing_to_delete_in_an_empty_kb(self):
        at = self.run_page(DOCUMENTS_PATH, FakeClient())
        self.assertIn("Nothing to delete in IT policies.", all_text(at))
        self.assertEqual([b.label for b in at.button if b.label == "Delete document"], [])

    def test_delete_errors_are_shown_in_plain_language(self):
        cases = (
            ("document_busy", 409, ui_messages.ERROR_TEXT["document_busy"], "error"),
            ("not_found", 404, "no longer exists", "info"),
        )
        for code, status_code, expected, level in cases:
            with self.subTest(code=code):
                error = ApiClientError("api", "api message", code=code, status_code=status_code)
                client = FakeClient(documents=[document("a.pdf", "success")], errors={"delete_document": error})
                at = self.run_page(DOCUMENTS_PATH, client)
                at.checkbox[0].check()
                at.run()
                self.delete_button(at).click()
                at.run()
                self.assertFalse(at.exception)
                shown = " ".join(str(element.value) for element in (at.error if level == "error" else at.info))
                self.assertIn(expected, shown)

    def test_api_down_shows_the_start_command(self):
        error = ApiClientError(KIND_CONNECTION, "Can't reach the API at http://127.0.0.1:8000.")
        at = self.run_page(DOCUMENTS_PATH, FakeClient(errors={"list_kbs": error}))
        self.assertIn("uvicorn", "\n".join(e.value for e in at.error))


class AskPageTest(PageTestCase):
    def ask(self, client, question="What are the board dimensions of the Pico?", view=ui_view.CUSTOMER):
        at = self.run_page(ASK_PATH, client, session_state={ui_view.VIEW_KEY: view})
        at.text_area[0].input(question)
        at.button[0].click()
        at.run()
        self.assertFalse(at.exception, [getattr(e, "value", e) for e in at.exception])
        return at

    def test_empty_state_names_the_kbs(self):
        at = self.run_page(ASK_PATH, FakeClient())
        self.assertIn("IT policies and Hardware datasheets", all_text(at))

    def test_example_fills_the_question_box_and_can_be_picked_again(self):
        client = FakeClient(ask_response=ask_result())
        at = self.run_page(ASK_PATH, client)
        at.button_group(key="ask_example").set_value("Banana bread?").run()
        self.assertFalse(at.exception)
        self.assertEqual("What is a good recipe for banana bread?", at.text_area[0].value)
        self.assertIsNone(at.button_group(key="ask_example").value)
        self.assertNotIn("ask", [call[0] for call in client.calls])
        at.button[0].click()
        at.run()
        self.assertIn(("ask", "What is a good recipe for banana bread?"), client.calls)

    def test_answer_with_routing_sources_latency_and_usage(self):
        client = FakeClient(ask_response=ask_result())
        at = self.ask(client, view=ui_view.ADMIN)
        text = all_text(at)
        self.assertIn(("ask", "What are the board dimensions of the Pico?"), client.calls)
        self.assertIn("Routed to Hardware datasheets", text)
        self.assertIn("Board dimensions are in hardware datasheets.", text)
        self.assertIn("The board is 51 × 21 mm [2].", text)
        self.assertNotIn("Off-topic", text)
        self.assertNotIn("fell back", text)
        # The cited source is shown as in the Customer view; the admin extras sit in one collapsed section.
        self.assertEqual([expander.label for expander in at.expander],
                         ["[2] pico-datasheet.pdf · p. 6–7", "Technical details"])
        self.assertFalse(at.expander[1].proto.expanded)
        self.assertIn("51 × 21 mm PCB", text)
        self.assertIn("Retrieval: 2 sources shown to the model, 1 cited", text)
        rows = self.retrieval(at)
        self.assertEqual([(row["#"], row["Document"], row["Page"], row["KB"], row["Cited"]) for row in rows], [
            (2, "pico-datasheet.pdf", "p. 6–7", "Hardware datasheets", True),
            (1, "pico-datasheet.pdf", "p. 4", "Hardware datasheets", False),  # the uncited source too
        ])
        self.assertEqual(rows[1]["Snippet"], "GPIO overview")
        metrics = {metric.label: metric.value for metric in at.metric}
        self.assertTrue(metrics["Latency"].endswith(" s"))
        self.assertEqual(metrics["Input tokens"], "3,593")
        self.assertEqual(metrics["LLM calls"], "2")
        usage_rows = dataframe_rows(at, 1)
        self.assertEqual([row["Step"] for row in usage_rows], ["route", "answer"])

    def retrieval(self, at):
        """The Technical details table of every source the model saw."""
        return dataframe_rows(at, 0)

    def reranked_result(self, **rerank):
        info = {"enabled": True, "applied": True, "model": "cross-encoder/ms-marco-MiniLM-L-6-v2",
                "candidates": 20, "top_n": 10, "latency_ms": 412.3, "error": None}
        info.update(rerank)
        sources = ask_result()["sources"]
        sources[0].update(rrf_rank=13, rerank_score=7.314)
        sources[1].update(rrf_rank=1, rerank_score=-2.5)
        return ask_result(sources=sources, rerank=info)

    def test_reranked_sources_show_rrf_rank_and_new_position(self):
        at = self.ask(FakeClient(ask_response=self.reranked_result()), view=ui_view.ADMIN)
        rows = self.retrieval(at)
        self.assertEqual([(row["#"], row["Cited"], row["Rank"], row["Re-rank score"], row["Chunk"]) for row in rows], [
            (2, True, "RRF #1 → #2", -2.5, "c2"),
            (1, False, "RRF #13 → #1", 7.314, "c1"),
        ])
        note = next(caption for caption in at.caption if caption.value.startswith("Re-ranked:"))
        self.assertEqual(note.value, "Re-ranked: the top 20 search results were scored again in 412 ms and the best 10 "
                                     "kept. \"RRF #a → #b\" shows how each source moved.")
        self.assertIn("cross-encoder/ms-marco-MiniLM-L-6-v2", note.proto.help)  # the model name, in the tooltip
        self.assertNotIn("ms-marco", all_text(at))

    def test_rerank_off_shows_rrf_ranks_only(self):
        sources = ask_result()["sources"]
        sources[0].update(rrf_rank=1, rerank_score=None)
        sources[1].update(rrf_rank=2, rerank_score=None)
        result = ask_result(sources=sources, rerank={"enabled": False, "applied": False, "model": None,
                                                     "candidates": 0, "top_n": 10, "latency_ms": None,
                                                     "error": None})
        at = self.ask(FakeClient(ask_response=result), view=ui_view.ADMIN)
        rows = self.retrieval(at)
        self.assertEqual([(row["#"], row["Rank"]) for row in rows], [(2, "RRF #2"), (1, "RRF #1")])
        self.assertTrue(all(row["Re-rank score"] is None or row["Re-rank score"] != row["Re-rank score"]
                            for row in rows))  # no score (pandas shows the null as None or NaN)
        self.assertIn("Re-ranking is off (RERANK_ENABLED=false)", all_text(at))

    def test_rerank_failure_is_a_warning(self):
        result = self.reranked_result(applied=False, latency_ms=None,
                                      error={"code": "internal_failure", "message": "x", "details": "y"})
        at = self.ask(FakeClient(ask_response=result), view=ui_view.ADMIN)
        self.assertIn("Re-ranking failed, so the sources are in RRF order.", [w.value for w in at.warning])

    def test_off_topic_badge(self):
        result = ask_result(off_topic=True, no_answer=True, kb_ids=[], sources=[],
                            route_reason="Sports aren't covered.", answer="I can answer questions about ...")
        result["usage"]["calls"] = result["usage"]["calls"][:1]
        text = all_text(self.ask(FakeClient(ask_response=result), "Who won the 1998 World Cup?"))
        self.assertIn("Off-topic", text)
        self.assertIn("Routed to no knowledge base", text)
        self.assertNotIn("No answer in the knowledge base", text)

    def test_fallback_and_no_answer_badges(self):
        result = ask_result(routing_fallback=True, no_answer=True, kb_ids=["it_policies", "hw_datasheets"])
        text = all_text(self.ask(FakeClient(ask_response=result), view=ui_view.ADMIN))
        self.assertIn("Routing fell back to all KBs", text)
        self.assertIn("No answer in the knowledge base", text)
        self.assertIn("Routed to IT policies, Hardware datasheets", text)
        customer = all_text(self.ask(FakeClient(ask_response=result)))
        self.assertIn("No answer in the knowledge base", customer)
        self.assertIn("Routed to IT policies, Hardware datasheets", customer)
        self.assertNotIn("fell back", customer)  # a routing internal: Admin view only

    def test_dollar_signs_stay_literal(self):
        result = ask_result(answer="It costs $4 or $5.")
        self.assertIn("It costs \\$4 or \\$5.", all_text(self.ask(FakeClient(ask_response=result))))

    def test_answer_is_body_markdown_as_the_model_wrote_it(self):
        answer = "Two rules apply [1]:\n\n- Encrypt it [2].\n2. Report it [3].\n\nThat's all."
        at = self.ask(FakeClient(ask_response=ask_result(answer=answer)))
        self.assertIn(answer, [m.value for m in at.markdown])
        self.assertFalse([m.value for m in at.markdown if "#" in m.value])  # no headings

    KB_BULLETS = ("You can ask about:\n\n- **IT policies**: University IT policies and procedures.\n"
                  "- **Hardware datasheets**: Public hardware datasheets.")

    def test_off_topic_reply_lists_the_enabled_kbs_instead_of_the_raw_string(self):
        result = ask_result(off_topic=True, no_answer=True, kb_ids=[], sources=[], answer="I can answer about ...")
        at = self.ask(FakeClient(ask_response=result), "What is a good recipe for banana bread?")
        self.assertIn("That question is outside what the knowledge bases cover.\n\n" + self.KB_BULLETS,
                      [m.value for m in at.markdown])
        self.assertNotIn("I can answer about", all_text(at))
        self.assertIn(":orange-badge[Off-topic]", all_text(at))  # the badge stays, in the routing caption

    def test_no_answer_reply_lists_the_enabled_kbs_only(self):
        kbs = [dict(kb) for kb in FakeClient().kbs]
        kbs[1]["enabled"] = False
        result = ask_result(no_answer=True, sources=[], answer="The knowledge base doesn't contain this.")
        at = self.ask(FakeClient(kbs=kbs, ask_response=result))
        self.assertIn("The knowledge bases don't contain this.\n\nYou can ask about:\n\n"
                      "- **IT policies**: University IT policies and procedures.", [m.value for m in at.markdown])
        self.assertNotIn("Public hardware datasheets.", all_text(at))  # the switched-off KB isn't offered

    def test_off_topic_reply_falls_back_to_the_raw_string_without_the_kb_list(self):
        result = ask_result(off_topic=True, no_answer=True, kb_ids=[], sources=[], answer="I can answer about ...")
        error = ApiClientError(KIND_CONNECTION, "Can't reach the API at http://127.0.0.1:8000.")
        at = self.ask(FakeClient(ask_response=result, errors={"list_kbs": error}))
        self.assertIn("I can answer about ...", [m.value for m in at.markdown])
        self.assertNotIn("You can ask about:", all_text(at))
        kbs = [dict(kb, enabled=False) for kb in FakeClient().kbs]  # every KB switched off: nothing to offer
        at = self.ask(FakeClient(kbs=kbs, ask_response=result))
        self.assertIn("I can answer about ...", [m.value for m in at.markdown])

    def test_busy_llm_shows_a_try_again_warning(self):
        error = ApiClientError(KIND_BUSY, "busy", code="llm_unavailable", retry_after=30)
        at = self.ask(FakeClient(errors={"ask": error}))
        self.assertIn("Try again in about 30 s", "\n".join(w.value for w in at.warning))

    def test_connection_error_is_shown(self):
        error = ApiClientError(KIND_CONNECTION, "Can't reach the API at http://127.0.0.1:8000.")
        at = self.ask(FakeClient(errors={"ask": error, "list_kbs": error}))
        self.assertIn("uvicorn", "\n".join(e.value for e in at.error))

    def judge_button(self, at):
        return next(button for button in at.button if button.label == "Judge this answer")

    def judge(self, client):
        at = self.ask(client, view=ui_view.ADMIN)
        self.assertNotIn("evaluate_answer", [call[0] for call in client.calls])
        self.judge_button(at).click()
        at.run()
        self.assertFalse(at.exception, [getattr(e, "value", e) for e in at.exception])
        return at

    def test_judge_button_shows_both_scores_and_the_reason(self):
        client = FakeClient(ask_response=ask_result(), judge_response=judge_result(
            unsupported_claims=["The board weighs 3 g."]))
        at = self.judge(client)
        self.assertIn(("evaluate_answer", "What are the board dimensions of the Pico?",
                       "The board is 51 × 21 mm [2].", ["c1", "c2"], 7), client.calls)
        scores = [m.value for m in at.markdown if "Faithfulness" in m.value]
        self.assertEqual(scores, [":green-badge[Faithfulness 5/5] :green-badge[Answer relevancy 4/5] "
                                  ":red-badge[1 unsupported claim]"])
        text = all_text(at)
        self.assertIn("Every claim is in source [2]", text)  # the reason, in the popover
        self.assertIn("- The board weighs 3 g.", text)
        self.assertIn("Judge used 900 input and 60 output tokens in 1 call(s).", text)
        # The answer is still on the page after the rerun the click caused.
        self.assertIn("The board is 51 × 21 mm [2].", text)

    def test_judge_error_shows_a_warning_without_scores(self):
        client = FakeClient(ask_response=ask_result(), judge_response=judge_result(
            faithfulness=None, answer_relevancy=None, reason=None,
            judge_error="The judge's reply was not usable after 2 attempts: the reply is not JSON"))
        at = self.judge(client)
        self.assertIn("couldn't be used", "\n".join(w.value for w in at.warning))
        self.assertNotIn("Faithfulness", all_text(at))

    def test_busy_judge_shows_a_try_again_warning(self):
        error = ApiClientError(KIND_BUSY, "busy", code="llm_unavailable", retry_after=30)
        at = self.judge(FakeClient(ask_response=ask_result(), errors={"evaluate_answer": error}))
        self.assertIn("Try again in about 30 s", "\n".join(w.value for w in at.warning))
        self.assertIn("The board is 51 × 21 mm [2].", all_text(at))

    def test_off_topic_answer_has_no_judge_button(self):
        result = ask_result(off_topic=True, no_answer=True, kb_ids=[], sources=[], answer="Not covered.")
        at = self.ask(FakeClient(ask_response=result), "Who won the 1998 World Cup?", view=ui_view.ADMIN)
        self.assertEqual([], [b.label for b in at.button if b.label == "Judge this answer"])

    def test_sources_show_ingested_age_stale_flag_and_source_link(self):
        sources = ask_result()["sources"]
        sources[0].update(source_url=None, ingested_at="2026-12-01T10:00:00Z", age_days=0, stale=False)
        sources[1].update(source_url="https://datasheets.example/pico datasheet.pdf",
                          ingested_at="2026-05-01T10:00:00Z", age_days=214, stale=True)
        at = self.ask(FakeClient(ask_response=ask_result(sources=sources)), view=ui_view.ADMIN)
        text = all_text(at)
        self.assertEqual([(row["Chunk"], row["Ingested"]) for row in self.retrieval(at)],
                         [("c2", "214 days ago (stale)"), ("c1", "Today")])
        self.assertIn("[Source document](https://datasheets.example/pico%20datasheet.pdf)", text)
        self.assertEqual(1, text.count("[Source document]"))  # none for the source without a URL

    def test_every_kb_disabled_badge_and_disabled_note(self):
        result = ask_result(no_answer=True, kb_ids=[], sources=[], all_kbs_disabled=True,
                            disabled_kb_ids=["it_policies", "hw_datasheets"],
                            answer="The knowledge base doesn't contain this.",
                            route_reason="Every knowledge base is disabled, so nothing was searched.")
        result["usage"] = {"input_tokens": 0, "output_tokens": 0, "calls": []}
        text = all_text(self.ask(FakeClient(ask_response=result), view=ui_view.ADMIN))
        self.assertIn("Every knowledge base is disabled", text)
        self.assertNotIn("No answer in the knowledge base", text)
        self.assertIn("Not searched, disabled on the Operations page: IT policies, Hardware datasheets", text)
        customer = all_text(self.ask(FakeClient(ask_response=result)))
        self.assertIn("Every knowledge base is disabled", customer)
        self.assertNotIn("No answer in the knowledge base", customer)

    def test_blank_question_warns_without_calling_the_api(self):
        client = FakeClient()
        at = self.ask(client, "   ")
        self.assertIn("Type a question first.", all_text(at))
        self.assertNotIn("ask", [call[0] for call in client.calls])

    def test_customer_sees_the_answer_one_routing_line_and_cited_sources_only(self):
        client = FakeClient(ask_response=self.reranked_result())
        at = self.ask(client)
        routing = [c.value for c in at.caption if "Routed to" in c.value]
        self.assertEqual(routing, [":blue-badge[Routed to Hardware datasheets] · Board dimensions are in hardware "
                                   "datasheets."])
        self.assertEqual([], [m.value for m in at.markdown if "Routed to" in m.value])  # a caption, not body text
        # The labelled answer comes first, as plain body Markdown; the routing line sits under it.
        order = [value for value in in_page_order(at.main)
                 if value in ("**Answer**", "The board is 51 × 21 mm [2].") or "Routed to" in value]
        self.assertEqual(order, ["**Answer**", "The board is 51 × 21 mm [2].", routing[0]])
        text = all_text(at)
        self.assertIn("The board is 51 × 21 mm [2].", text)
        self.assertEqual([expander.label for expander in at.expander], ["[2] pico-datasheet.pdf · p. 6–7"])
        self.assertIn("51 × 21 mm PCB", text)
        self.assertNotIn("GPIO overview", text)  # the uncited source
        self.assertNotIn("**Question:**", text)
        for technical in ("RRF", "Re-rank", "Chunk", "cross-encoder", "Not cited", "Why:"):
            self.assertNotIn(technical, text)
        self.assertEqual([], list(at.metric))
        self.assertEqual([], list(at.dataframe))
        self.assertEqual([], [b.label for b in at.button if b.label == "Judge this answer"])

    def test_customer_sees_the_cited_source_link_and_table_snippets_as_code(self):
        sources = ask_result()["sources"]
        # The API collapses a snippet's whitespace, so the rows of a table chunk arrive on one line.
        sources[1].update(chunk_type="table", source_url="https://datasheets.example/pico.pdf",
                          snippet="Table from Process_UserData.pdf, page 1 | Purpose | Approver | | --- | --- | "
                                  "| Legal | | | Criminal | UTD Attorney | | Cri…")
        sources[0].update(chunk_type="table", cited=True, snippet="Table from a.pdf | no separator row here |")
        at = self.ask(FakeClient(ask_response=ask_result(sources=sources)))
        self.assertEqual([code.value for code in at.code], [
            "Table from a.pdf | no separator row here |",  # not a table shape: shown as it came
            "Table from Process_UserData.pdf, page 1\n| Purpose | Approver |\n| --- | --- |\n| Legal |  |\n"
            "| Criminal | UTD Attorney |\n| Cri…",
        ])
        self.assertIn("[Source document](https://datasheets.example/pico.pdf)", all_text(at))

    def test_customer_sees_which_knowledge_bases_were_switched_off(self):
        result = ask_result(disabled_kb_ids=["it_policies"])
        text = all_text(self.ask(FakeClient(ask_response=result)))
        self.assertIn(":orange-badge[Not searched, switched off: IT policies]", text)
        self.assertNotIn("Operations page", text)

    def test_admin_view_does_not_repeat_the_question_either(self):
        at = self.ask(FakeClient(ask_response=ask_result()), view=ui_view.ADMIN)
        self.assertNotIn("**Question:**", all_text(at))
        self.assertIn("The board is 51 × 21 mm [2].", all_text(at))


class OperationsPageTest(PageTestCase):
    def test_toggles_show_the_stored_flags_and_a_switch_calls_the_api(self):
        kbs = [dict(KBS[0]), dict(KBS[1], enabled=False)]
        client = FakeClient(kbs=kbs, usage_response=usage_result())
        at = self.run_page(OPERATIONS_PATH, client)
        toggles = {toggle.label: toggle for toggle in at.toggle}
        self.assertEqual((toggles["IT policies"].value, toggles["Hardware datasheets"].value), (True, False))
        toggles["IT policies"].set_value(False).run()
        self.assertFalse(at.exception, [getattr(e, "value", e) for e in at.exception])
        self.assertIn(("set_kb_enabled", "it_policies", False), client.calls)
        self.assertIn("IT policies is now disabled", "\n".join(s.value for s in at.success))
        self.assertFalse({toggle.label: toggle for toggle in at.toggle}["IT policies"].value)

    def test_a_failed_switch_shows_the_error_and_the_stored_flag(self):
        error = ApiClientError(KIND_CONNECTION, "Can't reach the API at http://127.0.0.1:8000.")
        client = FakeClient(usage_response=usage_result(), errors={"set_kb_enabled": error})
        at = self.run_page(OPERATIONS_PATH, client)
        at.toggle[0].set_value(False).run()
        alerts = "\n".join(str(element.value) for element in list(at.error) + list(at.warning))
        self.assertIn("Couldn't change IT policies.", alerts)
        self.assertTrue(at.toggle[0].value)  # back to what the API stores

    def test_quality_numbers_sit_next_to_the_cost_per_question(self):
        at = self.run_page(OPERATIONS_PATH, FakeClient(usage_response=usage_result()))
        metrics = {metric.label: metric.value for metric in at.metric}
        self.assertEqual(metrics["Hit@5"], "86%")
        self.assertEqual(metrics["Faithfulness"], "5.00 / 5")
        self.assertEqual(metrics["Context recall"], "0.89")
        self.assertEqual(metrics["Est. cost per question (eval)"], "$0.0015")
        self.assertEqual(metrics["Est. cost per /ask (live)"], "$0.0012")
        self.assertEqual(metrics["Est. cost, all time"], "$0.0058")
        text = all_text(at)
        self.assertIn("**Quality**", text)
        self.assertIn("**Cost**", text)
        line = next(caption for caption in at.caption if caption.value.startswith("Latest eval:"))
        self.assertEqual(line.value, "Latest eval: RERANK-ON, Dec 1, 21:50, 15 questions.")
        # Commit and file name stay one hover away.
        self.assertEqual(line.proto.help, "Commit 507ec43, from eval run file eval_20261201_215050.json.")
        self.assertIn("free tier this project uses is billed $0", text)

    def test_usage_totals_per_kb_table_ingestion_and_recent_queries(self):
        at = self.run_page(OPERATIONS_PATH, FakeClient(usage_response=usage_result()))
        metrics = {metric.label: metric.value for metric in at.metric}
        self.assertEqual((metrics["Questions"], metrics["Input tokens"], metrics["Est. cost"]),
                         ("2", "7,000", "$0.0024"))
        self.assertEqual(metrics["Avg latency"], "2.4 s")
        per_kb = dataframe_rows(at, 0)
        self.assertEqual([row["Knowledge base"] for row in per_kb],
                         ["IT policies", "Hardware datasheets", "None (off-topic or every KB disabled)"])
        self.assertEqual((per_kb[1]["Enabled"], per_kb[1]["Queries"], per_kb[1]["Cost per query"]),
                         (False, 1, "$0.0012"))
        self.assertEqual([row["Step"] for row in dataframe_rows(at, 1)], ["route", "answer", "judge"])
        ingestion = dataframe_rows(at, 2)
        self.assertEqual((ingestion[0]["Chunks"], ingestion[0]["Model tokens"], ingestion[0]["Est. cost"]),
                         (120, 0, "$0"))
        recent = dataframe_rows(at, 3)
        self.assertEqual((recent[0]["Question"], recent[0]["Routed to"], recent[0]["Outcome"],
                          recent[0]["Est. cost"]),
                         ("Flash on the Pico?", "Hardware datasheets", "Answered", "$0.0012"))
        self.assertEqual(recent[0]["Asked"], ui_format.local_time("2026-12-04T15:59:00Z"))  # local, not UTC
        self.assertIn("counts in both rows", all_text(at))
        self.assertIn("Today started {0} (local midnight).".format(ui_format.local_time("2026-12-04T06:00:00Z")),
                      all_text(at))
        self.assertEqual([expander.label for expander in at.expander],
                         ["Per knowledge base", "Tokens per LLM step", "Ingestion", "Cost per query",
                          "Model prices used for the estimates"])
        self.assertFalse(any(expander.proto.expanded for expander in at.expander))  # tables start collapsed
        self.assertEqual(dataframe_rows(at, 4)[0]["Input per 1M tokens"], "$0.30")

    def test_all_time_period_switches_the_figures(self):
        at = self.run_page(OPERATIONS_PATH, FakeClient(usage_response=usage_result()))
        at.segmented_control(key="ops_period").set_value("all_time").run()
        metrics = {metric.label: metric.value for metric in at.metric}
        self.assertEqual(metrics["Questions"], "5")
        self.assertIn("1 judge call(s) not tied to a question", all_text(at))
        self.assertEqual(dataframe_rows(at, 0)[0]["Queries"], 3)

    def test_empty_states_without_eval_numbers_or_queries(self):
        at = self.run_page(OPERATIONS_PATH, FakeClient(usage_response=usage_result(latest_eval=None, recent=[])))
        text = all_text(at)
        self.assertIn("No eval numbers yet", text)
        self.assertIn("No questions asked yet", text)

    def test_api_down_shows_the_error(self):
        error = ApiClientError(KIND_CONNECTION, "Can't reach the API at http://127.0.0.1:8000.")
        at = self.run_page(OPERATIONS_PATH, FakeClient(errors={"list_kbs": error}))
        self.assertTrue(list(at.error) or list(at.warning))
        self.assertEqual([], list(at.toggle))

    def charts(self, at):
        """The page's Altair charts, in page order."""
        return list(at.get("vega_lite_chart"))

    def chart_values(self, chart):
        """A chart's data rows: Streamlit sends a DataFrame as Arrow datasets beside the Vega-Lite spec."""
        rows = []
        for dataset in chart.proto.datasets:
            rows.extend(dataframe_util.convert_arrow_bytes_to_pandas_df(dataset.data.data).to_dict("records"))
        return rows

    def test_charts_show_cost_and_tokens_per_kb_tokens_per_step_and_latency(self):
        at = self.run_page(OPERATIONS_PATH, FakeClient(usage_response=usage_result()))
        charts = self.charts(at)
        self.assertEqual(len(charts), 4)
        specs = [json.loads(chart.proto.spec) for chart in charts]
        cost, tokens, steps, latency = (self.chart_values(chart) for chart in charts)
        self.assertEqual([(row["Knowledge base"], row["Cost label"]) for row in cost],
                         [("IT policies", "$0.0012"), ("Hardware datasheets", "$0.0012")])  # no off-topic today
        self.assertEqual([row["Tokens"] for row in tokens], [3550, 3550])
        self.assertEqual([(row["Step"], row["Kind"], row["Tokens"]) for row in steps], [
            ("route", "Input", 300), ("route", "Output", 20), ("answer", "Input", 6700), ("answer", "Output", 30),
            ("judge", "Input", 0), ("judge", "Output", 0)])
        self.assertEqual(specs[2]["encoding"]["color"]["scale"]["range"], ["#008C74", "#C46A16"])
        self.assertEqual([(row["Question #"], row["Latency (s)"]) for row in latency], [(1, 2.8)])
        text = all_text(at)
        for title in ("Est. cost per knowledge base", "Tokens per knowledge base", "Tokens per step",
                      "Latency of recent questions"):
            self.assertIn(title, text)

    def test_all_time_charts_include_off_topic_questions(self):
        at = self.run_page(OPERATIONS_PATH, FakeClient(usage_response=usage_result()))
        at.segmented_control(key="ops_period").set_value("all_time").run()
        cost = self.chart_values(self.charts(at)[0])
        self.assertEqual([row["Knowledge base"] for row in cost],
                         ["IT policies", "Hardware datasheets", "No KB (off-topic)"])

    def test_no_charts_without_questions(self):
        at = self.run_page(OPERATIONS_PATH, FakeClient(usage_response=usage_result(today=figures(), recent=[])))
        self.assertEqual([], self.charts(at))
        self.assertIn("nothing to chart", all_text(at))


if __name__ == "__main__":
    unittest.main()
