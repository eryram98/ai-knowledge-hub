"""Operations modules (F12, F13) without the API: prices, config, query log, KB flags, provenance, eval summary, usage.

No network and no LLM: the query log gets hand-written call lists.
"""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from agent.agent_config import AgentConfig, KbInfo
from ingestion.ingestion_artifact_repository import SQLiteArtifactRepository
from ingestion.ingestion_status_repository import SQLiteIngestionStatusRepository
from operations import operations_config
from operations.operations_config import DEFAULT_FRESHNESS_STALE_DAYS, DEFAULT_MANIFEST_PATH, OperationsConfig
from operations.operations_eval_summary import (
    SOURCE_PROGRESS,
    SOURCE_RUN_FILE,
    latest_eval,
    latest_progress_row,
)
from operations.operations_kb_settings import SQLiteKbSettings
from operations.operations_prices import ModelPrices, load_model_prices
from operations.operations_provenance import (
    ManifestSourceUrls,
    age_days,
    document_provenance,
    freshness,
    parse_manifest,
)
from operations.operations_query_log import (
    KIND_ASK,
    KIND_JUDGE,
    OUTCOME_ANSWERED,
    OUTCOME_LLM_UNAVAILABLE,
    OUTCOME_OFF_TOPIC,
    SQLiteQueryLog,
)
from operations.operations_usage import local_midnight_utc, totals, usage_report

PRICES = ModelPrices({"model-a": {"input_usd_per_million": 1.0, "output_usd_per_million": 10.0},
                      "model-a-long": {"input_usd_per_million": 2.0, "output_usd_per_million": 20.0}},
                     source="https://example.test/pricing", checked_on="2026-12-01", tier="test tier")
ROUTE = {"step": "route", "model": "model-a", "input_tokens": 300, "output_tokens": 20}
ANSWER = {"step": "answer", "model": "model-a", "input_tokens": 3000, "output_tokens": 50}
JUDGE = {"step": "judge", "model": "model-a", "input_tokens": 1000, "output_tokens": 40}
# 300*1 + 20*10 + 3000*1 + 50*10 = 4000 -> 0.004 USD
ROUTE_ANSWER_COST = 0.004
JUDGE_COST = 0.0014


class TemporaryDatabaseCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.database_path = os.path.join(directory.name, "ops.sqlite3")


class ModelPricesTest(TemporaryDatabaseCase):
    def write(self, content):
        path = os.path.join(self.directory, "prices.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content if isinstance(content, str) else json.dumps(content))
        return path

    def test_exact_name_then_longest_prefix_with_a_dash(self):
        self.assertEqual(PRICES.price_for("model-a"), (1.0, 10.0))
        self.assertEqual(PRICES.price_for("model-a-001"), (1.0, 10.0))
        self.assertEqual(PRICES.price_for("model-a-long-002"), (2.0, 20.0))
        self.assertIsNone(PRICES.price_for("model-ab"))
        self.assertIsNone(PRICES.price_for(None))

    def test_estimate_sums_priced_calls_and_lists_unpriced_models(self):
        cost, unpriced = PRICES.estimate([ROUTE, ANSWER])
        self.assertAlmostEqual(cost, ROUTE_ANSWER_COST)
        self.assertEqual(unpriced, [])
        cost, unpriced = PRICES.estimate([ROUTE, dict(ANSWER, model="other")])
        self.assertAlmostEqual(cost, 0.0005)
        self.assertEqual(unpriced, ["other"])
        self.assertEqual(PRICES.estimate([dict(ROUTE, model="other")]), (None, ["other"]))
        self.assertEqual(PRICES.estimate([]), (0.0, []))

    def test_load_reads_models_source_and_date(self):
        prices = load_model_prices(self.write({"source": "s", "checked_on": "2026-12-01", "tier": "t", "models": {
            "m": {"input_usd_per_million": 0.3, "output_usd_per_million": 2.5, "note": "n"}}}))
        self.assertEqual(prices.price_for("m"), (0.3, 2.5))
        self.assertEqual(prices.as_dict()["checked_on"], "2026-12-01")
        self.assertEqual(prices.as_dict()["models"]["m"]["note"], "n")

    def test_bad_files_are_value_errors(self):
        bad = {
            "missing file": None,
            "not json": "{",
            "no models": {"source": "s"},
            "negative price": {"models": {"m": {"input_usd_per_million": -1, "output_usd_per_million": 1}}},
            "missing output": {"models": {"m": {"input_usd_per_million": 1}}},
            "bool price": {"models": {"m": {"input_usd_per_million": True, "output_usd_per_million": 1}}},
        }
        for label, content in bad.items():
            with self.subTest(label):
                path = os.path.join(self.directory, "missing.json") if content is None else self.write(content)
                with self.assertRaises(ValueError):
                    load_model_prices(path)

    def test_committed_prices_file_prices_the_default_model(self):
        prices = load_model_prices(operations_config.DEFAULT_MODEL_PRICES_PATH)
        with mock.patch.dict(os.environ, {"GEMINI_MODEL": ""}):
            default_model = AgentConfig().gemini_model
        self.assertIsNotNone(prices.price_for(default_model), default_model)
        self.assertTrue(prices.source.startswith("https://"))
        datetime.strptime(prices.checked_on, "%Y-%m-%d")


class OperationsConfigTest(unittest.TestCase):
    def test_stale_days_from_the_environment(self):
        cases = {"": DEFAULT_FRESHNESS_STALE_DAYS, "30": 30, "0": DEFAULT_FRESHNESS_STALE_DAYS,
                 "-5": DEFAULT_FRESHNESS_STALE_DAYS, "soon": DEFAULT_FRESHNESS_STALE_DAYS}
        for raw, expected in cases.items():
            with self.subTest(raw=raw), mock.patch.dict(os.environ, {"FRESHNESS_STALE_DAYS": raw}):
                if raw in ("0", "-5", "soon"):
                    with self.assertLogs("operations.operations_config", level="WARNING"):
                        config = OperationsConfig()
                else:
                    config = OperationsConfig()
                self.assertEqual(config.stale_days, expected)

    def test_default_is_180_days_and_manifest_path_is_the_corpus_manifest(self):
        self.assertEqual(DEFAULT_FRESHNESS_STALE_DAYS, 180)
        self.assertTrue(DEFAULT_MANIFEST_PATH.endswith(os.path.join("data", "corpus", "MANIFEST.md")))


class QueryLogTest(TemporaryDatabaseCase):
    def setUp(self):
        super().setUp()
        self.log = SQLiteQueryLog(self.database_path, PRICES)

    def test_ask_row_keeps_tokens_per_step_latency_and_cost(self):
        query_id = self.log.record_ask("Q?", ["hw_datasheets"], OUTCOME_ANSWERED, [ROUTE, ANSWER],
                                       rerank_latency_ms=900.0, total_latency_ms=2400.0,
                                       asked_at="2026-12-01T17:00:00Z")
        row = self.log.get(query_id)
        self.assertEqual(row["kind"], KIND_ASK)
        self.assertEqual(row["kb_ids"], ["hw_datasheets"])
        self.assertEqual((row["route_input_tokens"], row["route_output_tokens"]), (300, 20))
        self.assertEqual((row["answer_input_tokens"], row["answer_output_tokens"]), (3000, 50))
        self.assertEqual((row["judge_input_tokens"], row["judge_output_tokens"]), (0, 0))
        self.assertEqual((row["input_tokens"], row["output_tokens"]), (3300, 70))
        self.assertAlmostEqual(row["estimated_cost_usd"], ROUTE_ANSWER_COST)
        self.assertEqual((row["rerank_latency_ms"], row["total_latency_ms"]), (900.0, 2400.0))
        self.assertEqual(row["asked_at"], "2026-12-01T17:00:00Z")

    def test_judge_calls_join_their_ask_row_and_its_cost(self):
        query_id = self.log.record_ask("Q?", ["it_policies"], OUTCOME_ANSWERED, [ROUTE, ANSWER])
        self.assertTrue(self.log.add_judge_calls(query_id, [JUDGE]))
        row = self.log.get(query_id)
        self.assertEqual((row["judge_input_tokens"], row["judge_output_tokens"]), (1000, 40))
        self.assertAlmostEqual(row["estimated_cost_usd"], ROUTE_ANSWER_COST + JUDGE_COST)
        self.assertEqual(len(row["calls"]), 3)

    def test_judge_for_an_unknown_or_judge_row_is_refused_and_a_judge_row_stands_alone(self):
        self.assertFalse(self.log.add_judge_calls(999, [JUDGE]))
        judge_id = self.log.record_judge("Q?", [JUDGE], total_latency_ms=800.0)
        self.assertFalse(self.log.add_judge_calls(judge_id, [JUDGE]))
        row = self.log.get(judge_id)
        self.assertEqual((row["kind"], row["kb_ids"]), (KIND_JUDGE, []))
        self.assertAlmostEqual(row["estimated_cost_usd"], JUDGE_COST)

    def test_unpriced_model_gives_null_cost_and_is_listed(self):
        query_id = self.log.record_ask("Q?", [], OUTCOME_OFF_TOPIC, [dict(ROUTE, model="mystery")])
        row = self.log.get(query_id)
        self.assertIsNone(row["estimated_cost_usd"])
        self.assertEqual(row["unpriced_models"], ["mystery"])

    def test_rows_since_and_recent_newest_first(self):
        first = self.log.record_ask("old", [], OUTCOME_OFF_TOPIC, [ROUTE], asked_at="2026-11-30T10:00:00Z")
        second = self.log.record_ask("new", [], OUTCOME_OFF_TOPIC, [ROUTE], asked_at="2026-12-01T10:00:00Z")
        self.assertEqual([row["query_id"] for row in self.log.rows()], [first, second])
        self.assertEqual([row["query_id"] for row in self.log.rows(since="2026-12-01T00:00:00Z")], [second])
        self.assertEqual([row["query_id"] for row in self.log.recent(1)], [second])

    def test_reopening_keeps_rows(self):
        query_id = self.log.record_ask("Q?", [], OUTCOME_OFF_TOPIC, [ROUTE])
        self.assertEqual(SQLiteQueryLog(self.database_path, PRICES).get(query_id)["question"], "Q?")


class KbSettingsTest(TemporaryDatabaseCase):
    def test_kbs_are_enabled_until_disabled_and_keep_their_order(self):
        settings = SQLiteKbSettings(self.database_path)
        self.assertEqual(settings.enabled_map(["b", "a"]), {"b": True, "a": True})
        settings.set_enabled("a", False)
        self.assertEqual(settings.enabled_kb_ids(["b", "a"]), ["b"])
        settings.set_enabled("a", True)
        self.assertEqual(settings.enabled_kb_ids(["b", "a"]), ["b", "a"])
        settings.set_enabled("b", False)
        self.assertEqual(SQLiteKbSettings(self.database_path).enabled_map(["a", "b"]), {"a": True, "b": False})


MANIFEST = """# Corpus manifest

| Title | File | URL | KB | Downloaded on |
|---|---|---|---|---|
| Pico | `hw_datasheets/pico-datasheet.pdf` | https://datasheets.example/pico.pdf | hw_datasheets | 2026-10-20 |
| Pico 2 | `hw_datasheets/Pico 2 Datasheet.PDF` | | hw_datasheets | 2026-10-22 |
| Policy | `it_policies/policy.pdf` | see the website | it_policies | 2026-10-22 |

Notes that mention | pipes | are ignored when they aren't rows.
"""
NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)


class ProvenanceTest(TemporaryDatabaseCase):
    def test_parse_manifest_by_kb_and_file_name(self):
        entries = parse_manifest(MANIFEST)
        self.assertEqual(entries[("hw_datasheets", "pico-datasheet.pdf")], "https://datasheets.example/pico.pdf")
        self.assertIsNone(entries[("hw_datasheets", "pico 2 datasheet.pdf")])
        self.assertIsNone(entries[("it_policies", "policy.pdf")])  # not a URL
        self.assertNotIn(("", "file"), entries)

    def test_real_manifest_has_the_pico_url_and_a_blank_one(self):
        urls = ManifestSourceUrls(DEFAULT_MANIFEST_PATH)
        self.assertEqual(urls.url_for("hw_datasheets", "pico-datasheet.pdf"),
                         "https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf")
        self.assertIsNone(urls.url_for("hw_datasheets", "RP-008312-DS-2-pico-w-datasheet.pdf"))
        self.assertIsNone(urls.url_for("it_policies", "pico-datasheet.pdf"))  # another KB

    def test_url_for_matches_case_insensitively_and_rereads_a_changed_file(self):
        path = os.path.join(self.directory, "MANIFEST.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(MANIFEST)
        urls = ManifestSourceUrls(path)
        self.assertEqual(urls.url_for("HW_DATASHEETS", "PICO-DATASHEET.pdf"), "https://datasheets.example/pico.pdf")
        self.assertIsNone(urls.url_for("hw_datasheets", None))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(MANIFEST.replace("https://datasheets.example/pico.pdf", "https://new.example/pico.pdf"))
        os.utime(path, (time.time() + 5, time.time() + 5))
        self.assertEqual(urls.url_for("hw_datasheets", "pico-datasheet.pdf"), "https://new.example/pico.pdf")
        self.assertIsNone(ManifestSourceUrls(os.path.join(self.directory, "none.md")).url_for("a", "b.pdf"))

    def test_age_and_stale_flag_past_the_threshold(self):
        def ingested(days, hours=0):
            return (NOW - timedelta(days=days, hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(age_days(ingested(0, 5), NOW), 0)
        self.assertEqual(freshness(ingested(180, 1), NOW, 180), {"ingested_at": ingested(180, 1), "age_days": 180,
                                                                 "stale": False})
        self.assertTrue(freshness(ingested(181), NOW, 180)["stale"])
        self.assertEqual(age_days("2026-12-02T00:00:00Z", NOW), 0)  # clock skew never gives a negative age
        self.assertEqual(freshness(None, NOW, 180), {"ingested_at": None, "age_days": None, "stale": None})
        self.assertEqual(freshness("garbage", NOW, 180)["age_days"], None)

    def test_document_provenance_uses_completed_at_of_a_success_only(self):
        urls = ManifestSourceUrls(DEFAULT_MANIFEST_PATH)
        document = {"kb_id": "hw_datasheets", "original_filename": "pico-datasheet.pdf",
                    "ingestion_status": "success", "completed_at": "2026-11-21T12:00:00Z"}
        self.assertEqual(document_provenance(document, urls, NOW, 180), {
            "source_url": "https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf",
            "ingested_at": "2026-11-21T12:00:00Z", "age_days": 10, "stale": False})
        failed = dict(document, ingestion_status="failed")
        self.assertEqual(document_provenance(failed, urls, NOW, 180)["ingested_at"], None)


def write_run(directory, stamp, ids, label, hit_at_5=0.9, calls=None):
    results = [{"id": question_id} for question_id in ids]
    if calls is not None:
        for result in results:
            result["calls"] = calls
    summary = {"questions": len(ids), "routing_accuracy": 1.0, "hit_at_5": hit_at_5, "context_recall": 0.95,
               "faithfulness": 5.0, "answer_relevancy": 4.8, "judged": True, "passed": len(ids) - 1,
               "total_tokens": 4000 * len(ids), "judge_tokens": 1000 * len(ids)}
    path = os.path.join(directory, "eval_{0}.json".format(stamp))
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"commit": "abc1234", "label": label, "summary": summary, "results": results}, handle)
    return path


PROGRESS = """# PROGRESS

## Evaluation numbers

| Date | Commit | Eval set size | Routing accuracy | Hit@5 | Context recall | Faithfulness | Answer relevancy | Notes |
|---|---|---|---|---|---|---|---|---|
| 2026-12-01 | 507ec43-dirty | 15 | 100% (15/15) | 86% (12/14) | 0.89 | 5.00 (n=14) | 5.00 (n=14) | **RERANK-ON** (F7) |
| 2026-11-30 | 0255bda | 15 | 100% (15/15) | **100% (14/14)** | **1.00** | n/a | n/a | older |

## AI-written code
"""


class EvalSummaryTest(TemporaryDatabaseCase):
    def setUp(self):
        super().setUp()
        self.runs = os.path.join(self.directory, "runs")
        os.makedirs(self.runs)
        self.eval_set = os.path.join(self.directory, "eval_set.jsonl")
        with open(self.eval_set, "w", encoding="utf-8") as handle:
            handle.write("\n".join(json.dumps({"id": question_id}) for question_id in ("q01", "q02", "q03")))
        self.progress = os.path.join(self.directory, "PROGRESS.md")
        with open(self.progress, "w", encoding="utf-8") as handle:
            handle.write(PROGRESS)

    def test_newest_run_that_asked_every_question_wins_over_a_newer_partial_run(self):
        write_run(self.runs, "20261201_100000", ["q01", "q02", "q03"], "OLD-FULL", hit_at_5=0.5)
        write_run(self.runs, "20261201_110000", ["q01", "q02", "q03", "q01"], "NEW-FULL", calls=[ROUTE, ANSWER])
        write_run(self.runs, "20261201_120000", ["q01"], "PARTIAL")
        with open(os.path.join(self.runs, "eval_20261201_130000.json"), "w", encoding="utf-8") as handle:
            handle.write("{broken")
        result = latest_eval(self.runs, self.eval_set, self.progress, PRICES)
        self.assertEqual(result["source"], SOURCE_RUN_FILE)
        self.assertEqual((result["label"], result["file"]), ("NEW-FULL", "eval_20261201_110000.json"))
        self.assertEqual(result["run_at"], "2026-12-01 11:00")
        self.assertEqual(result["hit_at_5"], 0.9)
        self.assertEqual(result["ask_tokens_per_question"], 3000)
        self.assertAlmostEqual(result["estimated_cost_per_question_usd"], ROUTE_ANSWER_COST)
        self.assertEqual(result["priced_questions"], 4)

    def test_run_file_without_calls_has_no_cost(self):
        write_run(self.runs, "20261201_100000", ["q01", "q02", "q03"], "OLD")
        result = latest_eval(self.runs, self.eval_set, self.progress, PRICES)
        self.assertIsNone(result["estimated_cost_per_question_usd"])
        self.assertEqual(result["priced_questions"], 0)

    def test_progress_row_when_no_run_file_covers_the_set(self):
        write_run(self.runs, "20261201_120000", ["q01"], "PARTIAL")
        result = latest_eval(self.runs, self.eval_set, self.progress, PRICES)
        self.assertEqual(result["source"], SOURCE_PROGRESS)
        self.assertEqual((result["label"], result["commit"], result["run_at"], result["questions"]),
                         ("RERANK-ON", "507ec43-dirty", "2026-12-01", 15))
        self.assertEqual(result["routing_accuracy"], 1.0)
        self.assertAlmostEqual(result["hit_at_5"], 0.86)
        self.assertEqual((result["context_recall"], result["faithfulness"], result["answer_relevancy"]),
                         (0.89, 5.0, 5.0))
        self.assertIsNone(result["estimated_cost_per_question_usd"])

    def test_nothing_to_report(self):
        missing = os.path.join(self.directory, "missing")
        self.assertIsNone(latest_eval(missing, self.eval_set, missing, PRICES))
        with open(self.progress, "w", encoding="utf-8") as handle:
            handle.write(PROGRESS.split("| 2026-12-01")[0])
        self.assertIsNone(latest_progress_row(self.progress))

    def test_real_progress_file_has_a_latest_row(self):
        result = latest_progress_row(operations_config.DEFAULT_PROGRESS_PATH)
        self.assertIsNotNone(result)
        self.assertIsNotNone(result["routing_accuracy"])


class UsageReportTest(TemporaryDatabaseCase):
    def setUp(self):
        super().setUp()
        self.log = SQLiteQueryLog(self.database_path, PRICES)
        self.kb_infos = {"it_policies": KbInfo("it_policies", "IT policies", "d1"),
                         "hw_datasheets": KbInfo("hw_datasheets", "hardware datasheets", "d2")}
        self.now = datetime(2026, 12, 1, 15, 0, 0, tzinfo=timezone(timedelta(hours=-6)))

    def report(self, **kwargs):
        return usage_report(self.log, self.kb_infos, {"it_policies": True, "hw_datasheets": False},
                            kwargs.pop("ingestion", {}), PRICES, self.now, **kwargs)

    def test_local_midnight_is_converted_to_utc(self):
        self.assertEqual(local_midnight_utc(self.now), "2026-12-01T06:00:00Z")

    def test_today_all_time_per_kb_and_unrouted(self):
        # Yesterday local time (before 06:00 UTC), then three questions today.
        self.log.record_ask("old", ["it_policies"], OUTCOME_ANSWERED, [ROUTE, ANSWER], total_latency_ms=1000.0,
                            asked_at="2026-12-01T05:59:59Z")
        both = self.log.record_ask("both", ["it_policies", "hw_datasheets"], OUTCOME_ANSWERED, [ROUTE, ANSWER],
                                   rerank_latency_ms=800.0, total_latency_ms=3000.0, asked_at="2026-12-01T07:00:00Z")
        self.log.add_judge_calls(both, [JUDGE])
        self.log.record_ask("cake?", [], OUTCOME_OFF_TOPIC, [ROUTE], total_latency_ms=500.0,
                            asked_at="2026-12-01T08:00:00Z")
        self.log.record_ask("busy", ["hw_datasheets"], OUTCOME_LLM_UNAVAILABLE, [ROUTE], total_latency_ms=9000.0,
                            asked_at="2026-12-01T09:00:00Z")
        self.log.record_judge("judged alone", [JUDGE], asked_at="2026-12-01T10:00:00Z")
        body = self.report(ingestion={"it_policies": {"documents": 3, "chunks": 90, "table_chunks": 4}},
                           latest_eval={"label": "X"})

        today, all_time = body["today"], body["all_time"]
        self.assertEqual((today["queries"], all_time["queries"]), (3, 4))
        self.assertEqual((today["judge_only_calls"], today["errors"]), (1, 1))
        self.assertEqual(today["tokens_by_step"]["judge"], {"input_tokens": 2000, "output_tokens": 80})
        self.assertEqual(today["input_tokens"], 300 + 3000 + 1000 + 300 + 300 + 1000)
        route_cost = 0.0005
        self.assertAlmostEqual(today["estimated_cost_usd"],
                               ROUTE_ANSWER_COST + JUDGE_COST + route_cost * 2 + JUDGE_COST)
        self.assertAlmostEqual(today["cost_per_query_usd"],
                               (ROUTE_ANSWER_COST + JUDGE_COST + route_cost * 2) / 3)
        self.assertAlmostEqual(today["average_latency_ms"], (3000.0 + 500.0 + 9000.0) / 3)
        self.assertEqual(today["average_rerank_latency_ms"], 800.0)

        per_kb = {entry["kb_id"]: entry for entry in body["per_kb"]}
        self.assertEqual([entry["kb_id"] for entry in body["per_kb"]], ["it_policies", "hw_datasheets"])
        self.assertEqual((per_kb["it_policies"]["today"]["queries"], per_kb["it_policies"]["all_time"]["queries"]),
                         (1, 2))
        self.assertEqual(per_kb["hw_datasheets"]["today"]["queries"], 2)  # the two-KB question counts in both
        self.assertFalse(per_kb["hw_datasheets"]["enabled"])
        self.assertEqual(body["unrouted"]["today"]["queries"], 1)

        ingestion = {entry["kb_id"]: entry for entry in body["ingestion"]}
        self.assertEqual(ingestion["it_policies"], {"kb_id": "it_policies", "name": "IT policies", "documents": 3,
                                                    "chunks": 90, "table_chunks": 4, "model_tokens": 0,
                                                    "estimated_cost_usd": 0.0})
        self.assertEqual(ingestion["hw_datasheets"]["chunks"], 0)
        self.assertEqual(body["today_since"], "2026-12-01T06:00:00Z")
        self.assertEqual(len(body["recent_queries"]), 5)
        self.assertEqual(body["recent_queries"][0]["question"], "judged alone")
        self.assertEqual(body["prices"]["checked_on"], "2026-12-01")
        self.assertEqual(body["latest_eval"], {"label": "X"})

    def test_empty_log(self):
        result = totals([])
        self.assertEqual((result["queries"], result["estimated_cost_usd"]), (0, 0))
        self.assertIsNone(result["cost_per_query_usd"])
        self.assertIsNone(result["average_latency_ms"])
        self.assertIsNone(self.report()["latest_eval"])


class IngestionCountsTest(TemporaryDatabaseCase):
    def test_count_success_by_kb_counts_documents_chunks_and_table_chunks_of_ready_documents(self):
        status = SQLiteIngestionStatusRepository(self.database_path)
        artifacts = SQLiteArtifactRepository(self.database_path)
        for document_id, kb_id, finish in (("d1", "it_policies", "success"), ("d2", "it_policies", "success"),
                                           ("d3", "hw_datasheets", "failed")):
            status.create_queued({
                "document_id": document_id, "kb_id": kb_id, "original_filename": document_id + ".txt",
                "file_type": ".txt", "file_size_bytes": 10, "upload_timestamp": "2026-12-01T10:00:00Z",
                "ingestion_source": "UI"})
            status.mark_processing(document_id)
            chunks = [{"chunk_id": document_id + "-0", "chunk_index": 0, "start": 0, "end": 5, "text": "hello"},
                      {"chunk_id": document_id + "-1", "chunk_index": 1, "start": 5, "end": 9, "text": "| a |",
                       "chunk_type": "table"}]
            artifacts.save_document_artifacts(document_id, kb_id, "hello | a |", {}, "fixed", chunks)
            if finish == "success":
                status.mark_success(document_id)
            else:
                status.mark_failed(document_id, "broken")
        self.assertEqual(artifacts.count_success_by_kb(),
                         {"it_policies": {"documents": 2, "chunks": 4, "table_chunks": 2}})


if __name__ == "__main__":
    unittest.main()
