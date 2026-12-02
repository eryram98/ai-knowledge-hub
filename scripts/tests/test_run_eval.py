"""run_eval: the metrics (routing accuracy, hit@5, context recall, judge scores), call estimate, summary,
PROGRESS row and the ask-first path. The API client is a fake: no LLM, no network."""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import demo_common
import run_eval
from demo_common import ApiClientError

SINGLE = {"id": "q1", "question": "?", "expected_kb": "hw", "expected_source": "a.pdf", "expected_answer": "x",
          "tags": ["table"]}
BOTH = {"id": "q2", "question": "?", "expected_kb": ["it", "hw"], "expected_source": ["p.pdf", "a.pdf"],
        "expected_answer": "x"}
OFF = {"id": "q3", "question": "?", "expected_kb": "none", "expected_source": None, "expected_answer": "x"}


def response(kb_ids, documents=(), fallback=False, tokens=(10, 5)):
    return {"kb_ids": list(kb_ids), "routing_fallback": fallback, "no_answer": False, "answer": "a",
            "sources": [{"number": n, "chunk_id": "c{0}".format(n), "cited": n == 1, "document": d}
                        for n, d in enumerate(documents, start=1)],
            "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1],
                      "calls": [{"step": "route", "model": "m", "input_tokens": 1, "output_tokens": 1}]}}


class MetricsTest(unittest.TestCase):
    def test_routing_is_set_equality(self):
        self.assertTrue(run_eval.routing_correct(SINGLE, response(["hw"])))
        self.assertFalse(run_eval.routing_correct(SINGLE, response(["hw", "it"])))
        self.assertTrue(run_eval.routing_correct(BOTH, response(["hw", "it"])))
        self.assertFalse(run_eval.routing_correct(BOTH, response(["hw"])))

    def test_off_topic_expects_an_empty_route_and_a_fallback_is_wrong(self):
        self.assertTrue(run_eval.routing_correct(OFF, response([])))
        self.assertFalse(run_eval.routing_correct(OFF, response(["it", "hw"], fallback=True)))

    def test_hit_looks_only_at_the_first_five_sources(self):
        self.assertTrue(run_eval.hit_at_k(SINGLE, response(["hw"], ["x", "x", "x", "x", "a.pdf", "x"])))
        self.assertFalse(run_eval.hit_at_k(SINGLE, response(["hw"], ["x", "x", "x", "x", "x", "a.pdf"])))

    def test_hit_for_two_sources_needs_both(self):
        self.assertTrue(run_eval.hit_at_k(BOTH, response(["it", "hw"], ["p.pdf", "a.pdf"])))
        self.assertFalse(run_eval.hit_at_k(BOTH, response(["it", "hw"], ["p.pdf", "x"])))

    def test_off_topic_has_no_hit_value(self):
        self.assertIsNone(run_eval.hit_at_k(OFF, response([])))

    def test_call_estimate_counts_one_call_for_off_topic(self):
        self.assertEqual(5, run_eval.estimate_llm_calls([SINGLE, BOTH, OFF]))

    def test_judge_adds_one_call_per_on_topic_question_and_one_possible_retry(self):
        self.assertEqual(7, run_eval.estimate_llm_calls([SINGLE, BOTH, OFF], judge=True))
        self.assertEqual(2, run_eval.max_judge_retry_calls([SINGLE, BOTH, OFF], judge=True))
        self.assertEqual(0, run_eval.max_judge_retry_calls([SINGLE, BOTH, OFF]))

    def test_context_recall_is_the_share_of_expected_sources_in_the_top_five(self):
        self.assertEqual(1.0, run_eval.context_recall(SINGLE, response(["hw"], ["x", "a.pdf"])))
        self.assertEqual(0.0, run_eval.context_recall(SINGLE, response(["hw"], ["x"] * 5 + ["a.pdf"])))
        self.assertEqual(0.5, run_eval.context_recall(BOTH, response(["it", "hw"], ["p.pdf", "x"])))
        self.assertIsNone(run_eval.context_recall(OFF, response([])))

    def test_eval_set_file_is_valid(self):
        items = run_eval.load_eval_set(demo_common.EVAL_SET_PATH)
        self.assertEqual(15, len(items))
        self.assertEqual([f"q{n:02d}" for n in range(1, 16)], [i["id"] for i in items])
        self.assertEqual(1, sum(1 for i in items if i["expected_kb"] == "none"))
        self.assertEqual(1, sum(1 for i in items if isinstance(i["expected_kb"], list)))
        self.assertGreaterEqual(sum(1 for i in items if i["expected_kb"] == "hw_datasheets"), 5)
        self.assertGreaterEqual(sum(1 for i in items if i["expected_kb"] == "it_policies"), 5)
        self.assertGreaterEqual(sum(1 for i in items if "table" in i["tags"]), 2)
        self.assertEqual(1, sum(1 for i in items if "paraphrase" in i["tags"]))
        self.assertEqual(29, run_eval.estimate_llm_calls(items))
        self.assertEqual(43, run_eval.estimate_llm_calls(items, judge=True))
        allowed_tags = {"table", "paraphrase", "two_kb", "off_topic"}
        for item in items:
            self.assertEqual({"id", "question", "expected_kb", "expected_source", "expected_answer", "tags",
                              "certified"}, set(item))
            self.assertIs(False, item["certified"])
            self.assertLessEqual(set(item["tags"]), allowed_tags)


class EvaluateTest(unittest.TestCase):
    class Client:
        def __init__(self, outcomes, verdicts=()):
            self.outcomes = outcomes
            self.verdicts = list(verdicts)
            self.judged = []
            self.query_ids = []

        def ask(self, question):
            outcome = self.outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        def evaluate_answer(self, question, answer, sources, expected_answer=None, query_id=None):
            self.judged.append((question, answer, [s["chunk_id"] for s in sources], expected_answer))
            self.query_ids.append(query_id)
            verdict = self.verdicts.pop(0)
            if isinstance(verdict, Exception):
                raise verdict
            return verdict

    def test_results_and_summary(self):
        client = self.Client([response(["hw"], ["a.pdf"], tokens=(100, 20)), response(["hw"], ["x"]),
                              response([], tokens=(7, 3))])
        lines = []
        results = run_eval.evaluate(client, [SINGLE, SINGLE, OFF], out=lines.append,
                                   now=lambda: datetime(2026, 10, 23, 9, 30, 0))
        summary = run_eval.summarize(results)
        self.assertEqual(3, len(lines))
        self.assertEqual(3, summary["routing_correct"])
        self.assertEqual(0.5, summary["hit_at_5"])
        self.assertEqual(2, summary["on_topic"])
        self.assertEqual(145, summary["total_tokens"])
        self.assertEqual("09:30:00", results[0]["asked_at"])
        self.assertEqual("09:30:00", summary["first_asked_at"])

    def test_judge_gets_the_query_id_and_the_run_keeps_every_call(self):
        # F12: the API logs the judge's tokens on the /ask's row, and the run file can be priced per question.
        judge_call = {"step": "judge", "model": "m", "input_tokens": 50, "output_tokens": 10}
        verdict = {"faithfulness": 5, "answer_relevancy": 5, "unsupported_claims": [], "reason": "ok",
                   "judge_error": None, "usage": {"input_tokens": 50, "output_tokens": 10, "calls": [judge_call]}}
        asked = dict(response(["hw"], ["a.pdf"]), query_id=42)
        client = self.Client([asked, response([]), ApiClientError("busy", "rate limited")], verdicts=[verdict])
        results = run_eval.evaluate(client, [SINGLE, OFF, SINGLE], out=lambda line: None, judge=True)
        self.assertEqual([42], client.query_ids)
        self.assertEqual(["route", "judge"], [call["step"] for call in results[0]["calls"]])
        self.assertEqual(["route"], [call["step"] for call in results[1]["calls"]])
        self.assertEqual([], results[2]["calls"])
        self.assertNotIn("judge_calls", results[0])

    def test_judge_scores_on_topic_answers_only_and_records_failures(self):
        verdict = {"faithfulness": 4, "answer_relevancy": 5, "unsupported_claims": ["x"], "reason": "ok",
                   "judge_error": None, "usage": {"input_tokens": 50, "output_tokens": 10}}
        bad_reply = dict(verdict, faithfulness=None, answer_relevancy=None, reason=None,
                         judge_error="not usable after 2 attempts")
        client = self.Client(
            [response(["hw"], ["a.pdf"]), response(["hw"], ["x"]), response(["hw"], ["a.pdf"]), response([])],
            verdicts=[verdict, bad_reply, ApiClientError("busy", "rate limited", code="llm_unavailable")])
        lines = []
        results = run_eval.evaluate(client, [SINGLE, SINGLE, SINGLE, OFF], out=lines.append, judge=True)
        self.assertEqual(3, len(client.judged))  # not the off-topic question
        self.assertEqual(("?", "a", ["c1"], "x"), client.judged[0])
        self.assertEqual((4, 5, ["x"], "ok", None, 60),
                         tuple(results[0][k] for k in ("faithfulness", "answer_relevancy", "unsupported_claims",
                                                       "judge_reason", "judge_error", "judge_tokens")))
        self.assertIn("not usable", results[1]["judge_error"])
        self.assertIn("llm_unavailable", results[2]["judge_error"])
        self.assertIsNone(results[3]["faithfulness"])
        self.assertIn("faith 4 rel 5", lines[0])
        self.assertIn("judge ERROR", lines[2])

        summary = run_eval.summarize(results, judge=True)
        # The unusable reply's tokens count too: the call was made and paid for.
        self.assertEqual((1, 2, 4.0, 5.0, 120), (summary["judged_questions"], summary["judge_errors"],
                                                summary["faithfulness"], summary["answer_relevancy"],
                                                summary["judge_tokens"]))
        self.assertEqual({"on_topic": 3, "hits": 2, "hit_at_5": 2 / 3, "context_recall": 2 / 3},
                         summary["by_tag"]["table"])
        table = "\n".join(run_eval.summary_table(summary))
        self.assertIn("Faithfulness (1-5)", table)
        self.assertIn("4.00 (n=1)", table)
        self.assertIn("table: hit@5 / recall", table)
        self.assertIn("Judge errors", table)

    def test_without_judge_no_judge_calls_and_no_judge_rows(self):
        client = self.Client([response(["hw"], ["a.pdf"])])
        results = run_eval.evaluate(client, [SINGLE], out=lambda _l: None)
        self.assertEqual([], client.judged)
        summary = run_eval.summarize(results)
        self.assertNotIn("faithfulness", summary)
        self.assertNotIn("Faithfulness (1-5)", "\n".join(run_eval.summary_table(summary)))

    def test_ask_error_is_not_judged(self):
        client = self.Client([ApiClientError("busy", "rate limited", code="llm_unavailable")])
        results = run_eval.evaluate(client, [SINGLE], out=lambda _l: None, judge=True)
        self.assertEqual([], client.judged)
        self.assertEqual(0.0, results[0]["context_recall"])

    def test_an_api_error_is_recorded_not_raised(self):
        client = self.Client([ApiClientError("busy", "rate limited", code="llm_unavailable")])
        results = run_eval.evaluate(client, [SINGLE], out=lambda _l: None)
        self.assertIn("llm_unavailable", results[0]["error"])
        self.assertFalse(results[0]["routing_correct"])
        self.assertFalse(results[0]["hit"])
        self.assertEqual(1, run_eval.summarize(results)["errors"])


class TagRepeatAndPassTest(unittest.TestCase):
    """F8: --tag and --repeat, and the pass rate per question (the answer model is not deterministic)."""

    def test_select_items_filters_by_tag_and_repeats_each_in_a_row(self):
        self.assertEqual(["q1", "q1", "q1"], [i["id"] for i in run_eval.select_items([SINGLE, BOTH, OFF], "table", 3)])
        self.assertEqual(["q1", "q2", "q3"], [i["id"] for i in run_eval.select_items([SINGLE, BOTH, OFF])])
        self.assertEqual([], run_eval.select_items([SINGLE], "two_kb"))
        with self.assertRaises(ValueError):
            run_eval.select_items([SINGLE], repeat=0)
        self.assertEqual(6, run_eval.estimate_llm_calls(run_eval.select_items([SINGLE, OFF], "table", 3)))

    def result(self, **overrides):
        base = {"error": None, "routing_correct": True, "hit": True, "no_answer": False,
                "faithfulness": 5, "answer_relevancy": 4}
        base.update(overrides)
        return base

    def test_pass_rules(self):
        self.assertTrue(run_eval.passed(self.result()))
        self.assertTrue(run_eval.passed(self.result(), judge=True))
        self.assertFalse(run_eval.passed(self.result(no_answer=True)))
        self.assertFalse(run_eval.passed(self.result(hit=False)))
        self.assertFalse(run_eval.passed(self.result(routing_correct=False)))
        self.assertFalse(run_eval.passed(self.result(error="llm_unavailable: busy")))
        self.assertFalse(run_eval.passed(self.result(answer_relevancy=3), judge=True))
        self.assertTrue(run_eval.passed(self.result(answer_relevancy=3)))  # scores ignored without the judge
        self.assertFalse(run_eval.passed(self.result(faithfulness=None), judge=True))  # a judge error isn't a pass
        self.assertTrue(run_eval.passed(self.result(hit=None, no_answer=True)))  # off topic routed to none

    def test_repeated_runs_get_a_pass_rate_per_question(self):
        no_answer = dict(response(["hw"], ["a.pdf"]), no_answer=True)
        client = EvaluateTest.Client([response(["hw"], ["a.pdf"]), no_answer, response(["hw"], ["a.pdf"]),
                                      response([])])
        results = run_eval.evaluate(client, run_eval.select_items([SINGLE], repeat=3) + [OFF], out=lambda _l: None)
        self.assertEqual([True, False, True, True], [r["passed"] for r in results])
        summary = run_eval.summarize(results)
        self.assertEqual({"q1": {"passes": 2, "runs": 3}, "q3": {"passes": 1, "runs": 1}}, summary["pass_rates"])
        self.assertEqual(3, summary["passed"])
        table = "\n".join(run_eval.summary_table(summary))
        self.assertIn("q1 pass rate", table)
        self.assertIn("2/3", table)
        self.assertIn("Passed runs", table)

    def test_ids_select_questions_and_pause_waits_between_them(self):
        self.assertEqual(["q1", "q3"], [i["id"] for i in run_eval.select_items([SINGLE, BOTH, OFF], ids={"q1", "q3"})])
        client = EvaluateTest.Client([response(["hw"], ["a.pdf"]), response([])])
        pauses = []
        run_eval.evaluate(client, [SINGLE, OFF], out=lambda _l: None, pause_seconds=4.0, sleep=pauses.append)
        self.assertEqual([4.0], pauses)  # between questions only, not before the first

    def test_single_runs_show_no_per_question_rates(self):
        client = EvaluateTest.Client([response(["hw"], ["a.pdf"])])
        summary = run_eval.summarize(run_eval.evaluate(client, [SINGLE], out=lambda _l: None))
        self.assertNotIn("pass rate", "\n".join(run_eval.summary_table(summary)))

    def test_main_prints_repeat_and_tag_in_the_plan(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "set.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(json.dumps(item) for item in (SINGLE, BOTH, OFF)))
            client = mock.Mock()
            lines = []
            with mock.patch.object(run_eval, "ApiClient", return_value=client), \
                    mock.patch("builtins.print", side_effect=lambda *a: lines.append(" ".join(map(str, a)))), \
                    mock.patch("builtins.input", return_value="n"):
                self.assertEqual(1, run_eval.main(["--eval-set", path, "--tag", "table", "--repeat", "2",
                                                   "--judge"]))
                self.assertEqual(1, run_eval.main(["--eval-set", path, "--tag", "nothing"]))
        self.assertIn("2 question run(s) (1 each x2) through POST /ask and POST /evaluate/answer: 6 LLM calls",
                      lines[0])
        self.assertIn("No questions match tag 'nothing'.", lines)
        client.ask.assert_not_called()


class ProgressRowTest(unittest.TestCase):
    TEXT = ("## Evaluation numbers\n\n"
            "| Date | Commit | Eval set size | Routing accuracy | Hit@5 | Context recall | Faithfulness "
            "| Answer relevancy | Notes |\n"
            "|---|---|---|---|---|---|---|---|---|\n"
            "| | | | | | | No runs yet. The first run is in F6. |\n\n## AI-written code\n")

    def summary(self):
        return {"questions": 8, "routing_correct": 7, "routing_accuracy": 0.875, "on_topic": 7, "hits": 6,
                "hit_at_5": 6 / 7, "context_recall": 6 / 7, "total_tokens": 9000, "judge_tokens": 0,
                "median_latency_seconds": 2.5, "max_latency_seconds": 8.0, "errors": 0,
                "first_asked_at": "14:05:01", "last_asked_at": "14:09:30", "judged": False,
                "by_tag": {"table": {"on_topic": 2, "hits": 1, "hit_at_5": 0.5, "context_recall": 0.5}}}

    def test_row_replaces_the_placeholder_and_keeps_the_rest(self):
        row = run_eval.progress_row(self.summary(), "2026-10-23", "abc123")
        self.assertIn("88% (7/8)", row)
        self.assertIn("86% (6/7)", row)
        self.assertIn("asked 14:05:01-14:09:30 local", row)
        self.assertIn("| 0.86 | not run | not run |", row)
        self.assertIn("table questions hit@5 50% (1/2)", row)
        self.assertEqual(9, row.count("|") - 1)
        updated = run_eval.add_progress_row(self.TEXT, row)
        self.assertNotIn("No runs yet", updated)
        lines = updated.split("\n")
        self.assertTrue(lines[4].startswith("| 2026-10-23 | abc123 | 8 |"))
        self.assertIn("## AI-written code", updated)

    def test_judged_row_has_scores_and_the_label(self):
        summary = dict(self.summary(), judged=True, judged_questions=7, judge_errors=1, faithfulness=4.5,
                       answer_relevancy=4.0, judge_tokens=700)
        row = run_eval.progress_row(summary, "2026-12-01", "abc", label="BASELINE")
        self.assertIn("| 4.50 (n=7) | 4.00 (n=7) | **BASELINE**;", row)
        self.assertIn("9000 tokens (700 judge)", row)
        self.assertIn("1 judge error(s)", row)

    def test_second_row_goes_above_the_first(self):
        first = run_eval.add_progress_row(self.TEXT, "| first |")
        second = run_eval.add_progress_row(first, "| second |")
        self.assertLess(second.index("| second |"), second.index("| first |"))


def reranked(base, applied=True, latency_ms=400.0, enabled=True):
    """base with F7 fields: an /ask "rerank" block and rrf_rank/rerank_score per source."""
    result = dict(base, rerank={"enabled": enabled, "applied": applied, "model": "ce", "candidates": 20,
                                "top_n": 10, "latency_ms": latency_ms if applied else None, "error": None})
    result["sources"] = [dict(source, rrf_rank=13 - index, rerank_score=2.5 if applied else None,
                              chunk_type="table" if index == 0 else "text")
                         for index, source in enumerate(base["sources"])]
    return result


class RerankTest(unittest.TestCase):
    def test_each_run_records_rerank_fields_and_source_ranks(self):
        client = EvaluateTest.Client([reranked(response(["hw"], ["a.pdf", "b.pdf"]), latency_ms=412.0)])
        lines = []
        results = run_eval.evaluate(client, [SINGLE], out=lines.append)
        result = results[0]
        self.assertEqual((result["rerank_enabled"], result["rerank_applied"], result["rerank_latency_ms"]),
                         (True, True, 412.0))
        self.assertEqual(result["sources"][0], {"number": 1, "document": "a.pdf", "page_start": None,
                                                "chunk_type": "table", "rrf_rank": 13, "rerank_score": 2.5,
                                                "cited": True})
        self.assertIn("rerank 412 ms", lines[0])

    def test_older_api_and_errors_have_no_rerank_values(self):
        client = EvaluateTest.Client([response(["hw"], ["a.pdf"]), ApiClientError("api", "down", code="x")])
        results = run_eval.evaluate(client, [SINGLE, SINGLE], out=lambda _l: None)
        for result in results:
            self.assertIsNone(result["rerank_enabled"])
            self.assertIsNone(result["rerank_latency_ms"])
        self.assertEqual(results[1]["sources"], [])
        summary = run_eval.summarize(results)
        self.assertEqual(summary["rerank"], "unknown")
        self.assertEqual(run_eval.rerank_label(summary), "unknown")
        self.assertNotIn("re-rank", run_eval.progress_row(summary, "2026-12-02", "abc"))

    def test_summary_median_and_label_on_and_off(self):
        on = EvaluateTest.Client([reranked(response(["hw"], ["a.pdf"]), latency_ms=ms)
                                  for ms in (300.0, 500.0, 900.0)] + [reranked(response([]), applied=False)])
        summary = run_eval.summarize(run_eval.evaluate(on, [SINGLE, SINGLE, SINGLE, OFF], out=lambda _l: None))
        self.assertEqual((summary["rerank"], summary["rerank_applied"]), ("on", 3))
        self.assertEqual((summary["rerank_latency_median_ms"], summary["rerank_latency_max_ms"]), (500.0, 900.0))
        self.assertEqual(run_eval.rerank_label(summary), "on, applied 3/4, median 500 ms (max 900 ms)")
        self.assertIn("Re-ranking", " ".join(run_eval.summary_table(summary)))
        self.assertIn("re-rank on, applied 3/4", run_eval.progress_row(summary, "2026-12-02", "abc"))

        off = EvaluateTest.Client([reranked(response(["hw"], ["a.pdf"]), applied=False, enabled=False)])
        summary = run_eval.summarize(run_eval.evaluate(off, [SINGLE], out=lambda _l: None))
        self.assertEqual(run_eval.rerank_label(summary), "off")
        self.assertIsNone(summary["rerank_latency_median_ms"])

    def test_warm_up_reports_what_the_search_did(self):
        cases = [
            ({"rerank": {"enabled": True, "applied": True, "latency_ms": 10712.0, "error": None}},
             "first call 10712 ms"),
            ({"rerank": {"enabled": False, "applied": False, "error": None}}, "re-ranking off"),
            ({"rerank": {"enabled": True, "applied": False, "error": {"details": "Re-ranking failed"}}}, "FAILED"),
            ({"merged": []}, "reports no re-ranking"),
            (ApiClientError("connection", "no api"), "failed"),
        ]
        for outcome, expected in cases:
            with self.subTest(expected=expected):
                client = mock.Mock()
                if isinstance(outcome, Exception):
                    client.search.side_effect = outcome
                else:
                    client.search.return_value = outcome
                printed = []
                run_eval.warm_up(client, "q?", out=printed.append)
                client.search.assert_called_once_with("q?")
                self.assertIn(expected, printed[0])


class MainTest(unittest.TestCase):
    def test_declining_makes_no_ask_calls(self):
        with mock.patch.object(run_eval, "ApiClient") as client_class, \
                mock.patch("builtins.input", return_value="n"):
            client_class.return_value.list_kbs.return_value = []
            self.assertEqual(1, run_eval.main(["--no-progress"]))
        client_class.return_value.ask.assert_not_called()

    def test_judge_run_prints_the_planned_calls_before_asking(self):
        printed = []
        with mock.patch.object(run_eval, "ApiClient") as client_class, \
                mock.patch("builtins.input", return_value="n"), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            client_class.return_value.list_kbs.return_value = []
            self.assertEqual(1, run_eval.main(["--no-progress", "--judge"]))
        self.assertIn("43 LLM calls planned, up to 57 if every judge reply needs its retry", printed[0])
        client_class.return_value.ask.assert_not_called()
        client_class.return_value.evaluate_answer.assert_not_called()

    def test_an_unreachable_api_stops_before_asking(self):
        with mock.patch.object(run_eval, "ApiClient") as client_class:
            client_class.return_value.list_kbs.side_effect = ApiClientError("connection", "no api")
            self.assertEqual(1, run_eval.main(["--yes"]))
        client_class.return_value.ask.assert_not_called()

    def test_full_run_saves_the_run_and_can_skip_progress(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "set.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(SINGLE) + "\n")
            runs = os.path.join(root, "runs")
            with mock.patch.object(run_eval, "ApiClient") as client_class, \
                    mock.patch.object(demo_common, "EVAL_RUNS_DIR", runs), \
                    mock.patch.object(run_eval, "git_commit_label", return_value="abc"):
                client_class.return_value.list_kbs.return_value = []
                client_class.return_value.ask.return_value = response(["hw"], ["a.pdf"])
                client_class.return_value.evaluate_answer.return_value = {
                    "faithfulness": 5, "answer_relevancy": 5, "reason": "ok", "judge_error": None}
                code = run_eval.main(["--yes", "--no-progress", "--judge", "--label", "BASELINE",
                                      "--eval-set", path])
            saved = os.listdir(runs) if os.path.isdir(runs) else []
            with open(os.path.join(runs, saved[0]), encoding="utf-8") as handle:
                run = json.load(handle)
        self.assertEqual(0, code)
        self.assertEqual(1, len(saved))
        self.assertEqual("BASELINE", run["label"])
        self.assertEqual(5.0, run["summary"]["faithfulness"])
        self.assertEqual(5, run["results"][0]["faithfulness"])
        # One /search warms the models up before the timed question.
        names = [call[0] for call in client_class.return_value.method_calls]
        self.assertLess(names.index("search"), names.index("ask"))


if __name__ == "__main__":
    unittest.main()
