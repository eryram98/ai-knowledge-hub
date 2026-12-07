"""F12 and F13 through TestClient: KB enable/disable, the query log, GET /usage, provenance and the 3+ KB fallback.

Documents go through the real upload endpoint and worker (fake embedder,
in-memory Chroma). The LLM is always a FakeLlm; route() is scripted except in
the real-router fallback test. The MANIFEST, eval runs and PROGRESS files are
temp copies, and "now" is fixed, so nothing depends on the machine's data.
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(CURRENT_DIR), "app")
for path in (APP_DIR, CURRENT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from fastapi.testclient import TestClient

from agent_fakes import FAKE_INPUT_TOKENS, FAKE_MODEL, FAKE_OUTPUT_TOKENS, KB_INFOS, FakeLlm
from indexing_fakes import FakeEmbedder, ephemeral_vector_index
from test_api_ask import DATASHEET_QUESTION, AskApiTestCase, scripted_router
from test_api_evaluate import judge_reply
from test_api_search import KB_IDS, make_config, make_retrieval_config

from agent.agent_answer import NO_ANSWER_SENTENCE
from agent.agent_config import KbInfo
from agent.agent_llm import LlmUnavailableError
from api.api_app import ALL_KBS_DISABLED_REASON, create_app
from ingestion.ingestion_status_repository import SQLiteIngestionStatusRepository
from operations.operations_config import OperationsConfig
from operations.operations_prices import ModelPrices
from operations.operations_query_log import (
    KIND_JUDGE,
    OUTCOME_ALL_DISABLED,
    OUTCOME_ANSWERED,
    OUTCOME_LLM_UNAVAILABLE,
    OUTCOME_OFF_TOPIC,
)

GPIO_URL = "https://datasheets.example/gpio.md"
MANIFEST = """| Title | File | URL | KB | Downloaded on |
|---|---|---|---|---|
| GPIO | `hw_datasheets/gpio.md` | {0} | hw_datasheets | 2026-10-20 |
| Policy | `it_policies/policy.txt` | | it_policies | 2026-10-20 |
""".format(GPIO_URL)
# 1 USD per 1M input tokens and 10 per 1M output tokens: route + answer = 200 * 1 + 40 * 10 = 600 -> 0.0006 USD.
PRICES = ModelPrices({FAKE_MODEL: {"input_usd_per_million": 1.0, "output_usd_per_million": 10.0}},
                     source="https://example.test/pricing", checked_on="2026-12-01", tier="test")
CALL_COST = (FAKE_INPUT_TOKENS * 1.0 + FAKE_OUTPUT_TOKENS * 10.0) / 1000000.0
STALE_AFTER_DAYS = 180
AGE_DAYS = 200
HR_INFO = KbInfo("hr_handbook", "HR handbook", "public employee handbooks (leave, benefits)")


class BrokenQueryLog(object):
    """A query log whose writes fail, to show /ask never fails because of logging."""

    def record_ask(self, *args, **kwargs):
        raise RuntimeError("disk full")

    def record_judge(self, *args, **kwargs):
        raise RuntimeError("disk full")

    def add_judge_calls(self, *args, **kwargs):
        raise RuntimeError("disk full")


class OperationsApiTestCase(AskApiTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        self.operations_config = OperationsConfig()
        self.operations_config.stale_days = STALE_AFTER_DAYS
        self.operations_config.manifest_path = self.write("MANIFEST.md", MANIFEST)
        self.operations_config.eval_runs_dir = os.path.join(self.directory, "runs")
        self.operations_config.eval_set_path = self.write("eval_set.jsonl", json.dumps({"id": "q01"}))
        self.operations_config.progress_path = os.path.join(self.directory, "PROGRESS.md")
        os.makedirs(self.operations_config.eval_runs_dir)
        self.status_repository = SQLiteIngestionStatusRepository(os.path.join(self.directory, "api.sqlite3"))
        self.embedder = FakeEmbedder()
        self.llm = FakeLlm("route reply", "GPIO17 doubles as a UART pin [1].")
        self.app = self.build_app()

    def build_app(self, config=None, kb_infos=None, query_log=None):
        return create_app(
            config=config or make_config(), status_repository=self.status_repository,
            upload_dir=os.path.join(self.directory, "uploads"), embedder=self.embedder,
            vector_index=ephemeral_vector_index(self), retrieval_config=make_retrieval_config(),
            llm=self.llm, kb_infos=kb_infos or KB_INFOS, operations_config=self.operations_config,
            model_prices=PRICES, query_log=query_log,
            now=lambda: datetime.now(timezone.utc) + timedelta(days=AGE_DAYS),
        )

    def write(self, name, text):
        path = os.path.join(self.directory, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def disable(self, client, kb_id):
        response = client.patch("/kbs/" + kb_id, json={"enabled": False})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()


class TestKbEnableDisable(OperationsApiTestCase):
    def test_kbs_are_enabled_by_default_and_patch_toggles_the_stored_flag(self):
        with TestClient(self.app) as client:
            self.assertEqual([kb["enabled"] for kb in client.get("/kbs").json()["kbs"]], [True, True])
            entry = self.disable(client, "hw_datasheets")
            self.assertEqual((entry["kb_id"], entry["enabled"], entry["name"]),
                             ("hw_datasheets", False, "Hardware datasheets"))
            self.assertIn("counts", entry)
            self.assertEqual([kb["enabled"] for kb in client.get("/kbs").json()["kbs"]], [True, False])
            enabled = client.patch("/kbs/HW_Datasheets", json={"enabled": True})
            self.assertEqual(enabled.json()["enabled"], True)
        self.assertEqual(self.app.state.kb_settings.enabled_map(KB_IDS), {"it_policies": True, "hw_datasheets": True})

    def test_patch_validation(self):
        with TestClient(self.app) as client:
            self.assertCanonicalError(client.patch("/kbs/hr_handbook", json={"enabled": False}), 400, "unknown_kb")
            for payload in ({}, {"enabled": "no"}, {"enabled": 0}, {"enabled": None}):
                with self.subTest(payload=payload):
                    self.assertCanonicalError(client.patch("/kbs/it_policies", json=payload), 400,
                                              "validation_failed")

    def test_search_skips_disabled_kbs_even_when_named(self):
        with TestClient(self.app) as client:
            self.ingest_both(client)
            self.disable(client, "hw_datasheets")
            default = client.post("/search", json={"query": "gpio17 uart pin"}).json()
            named = client.post("/search", json={"query": "gpio17 uart pin",
                                                 "kb_ids": ["hw_datasheets", "it_policies"]}).json()
            only_disabled = client.post("/search", json={"query": "gpio17", "kb_ids": ["hw_datasheets"]})
        self.assertEqual((default["kb_ids"], default["skipped_kb_ids"]), (["it_policies"], ["hw_datasheets"]))
        self.assertEqual(list(default["results"]), ["it_policies"])
        self.assertEqual((named["kb_ids"], named["skipped_kb_ids"]), (["it_policies"], ["hw_datasheets"]))
        self.assertNotIn("gpio.md", json.dumps(named["merged"]))
        self.assertEqual(only_disabled.status_code, 200, only_disabled.text)
        body = only_disabled.json()
        self.assertEqual((body["kb_ids"], body["skipped_kb_ids"], body["results"], body["merged"]),
                         ([], ["hw_datasheets"], {}, []))

    def test_router_sees_only_enabled_kbs_and_the_off_topic_reply_lists_only_them(self):
        record = []
        with TestClient(self.app) as client:
            self.disable(client, "hw_datasheets")
            with patch("agent.agent_router.route", side_effect=scripted_router([], "cake", record=record)):
                body = client.post("/ask", json={"question": "Banana bread?"}).json()
        self.assertEqual(record, [("Banana bread?", {"it_policies": KB_INFOS["it_policies"].description})])
        self.assertTrue(body["off_topic"])
        self.assertEqual(body["disabled_kb_ids"], ["hw_datasheets"])
        self.assertIn(KB_INFOS["it_policies"].description, body["answer"])
        self.assertNotIn(KB_INFOS["hw_datasheets"].description, body["answer"])

    def test_route_naming_a_disabled_kb_breaks_the_contract(self):
        with TestClient(self.app) as client:
            self.disable(client, "hw_datasheets")
            with patch("agent.agent_router.route", side_effect=scripted_router(["hw_datasheets"])):
                with self.assertLogs("api.api_app", level="ERROR"):
                    response = client.post("/ask", json={"question": DATASHEET_QUESTION})
        body = self.assertCanonicalError(response, 500, "internal_failure")
        self.assertIn("disabled", body["details"])

    def test_every_kb_disabled_gives_the_no_answer_reply_without_an_llm_call(self):
        with TestClient(self.app) as client:
            self.ingest_both(client)
            for kb_id in KB_IDS:
                self.disable(client, kb_id)
            query_calls = len(self.embedder.query_calls)
            response = client.post("/ask", json={"question": DATASHEET_QUESTION})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(self.llm.calls, [])
        self.assertEqual(len(self.embedder.query_calls), query_calls)
        self.assertEqual((body["answer"], body["no_answer"], body["off_topic"], body["all_kbs_disabled"]),
                         (NO_ANSWER_SENTENCE, True, False, True))
        self.assertEqual((body["kb_ids"], body["disabled_kb_ids"], body["sources"]), ([], list(KB_IDS), []))
        self.assertEqual(body["route_reason"], ALL_KBS_DISABLED_REASON)
        self.assertEqual(body["usage"], {"input_tokens": 0, "output_tokens": 0, "calls": []})
        row = self.app.state.query_log.get(body["query_id"])
        self.assertEqual((row["outcome"], row["input_tokens"], row["estimated_cost_usd"]),
                         (OUTCOME_ALL_DISABLED, 0, 0.0))


class TestQueryLog(OperationsApiTestCase):
    def test_each_ask_writes_one_row_with_tokens_per_step_latency_and_cost(self):
        body = self.ask(scripted_router(["hw_datasheets"])).json()
        self.assertFalse(body["all_kbs_disabled"])
        self.assertEqual(body["disabled_kb_ids"], [])
        rows = self.app.state.query_log.rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["query_id"], body["query_id"])
        self.assertEqual((row["question"], row["kb_ids"], row["outcome"]),
                         (DATASHEET_QUESTION, ["hw_datasheets"], OUTCOME_ANSWERED))
        self.assertEqual((row["route_input_tokens"], row["route_output_tokens"]),
                         (FAKE_INPUT_TOKENS, FAKE_OUTPUT_TOKENS))
        self.assertEqual((row["answer_input_tokens"], row["answer_output_tokens"]),
                         (FAKE_INPUT_TOKENS, FAKE_OUTPUT_TOKENS))
        self.assertAlmostEqual(row["estimated_cost_usd"], 2 * CALL_COST)
        self.assertGreater(row["total_latency_ms"], 0)
        self.assertIsNone(row["rerank_latency_ms"])  # re-ranking is off in these tests

    def test_off_topic_and_llm_unavailable_are_logged_too(self):
        with TestClient(self.app) as client:
            with patch("agent.agent_router.route", side_effect=scripted_router([])):
                client.post("/ask", json={"question": "Cake?"})
            self.ingest_both(client)
            self.llm.replies = ["route reply", LlmUnavailableError("busy")]
            self.llm.calls.clear()
            with patch("agent.agent_router.route", side_effect=scripted_router(["hw_datasheets"])):
                with self.assertLogs("api.api_app", level="WARNING"):
                    failed = client.post("/ask", json={"question": DATASHEET_QUESTION})
        self.assertEqual(failed.status_code, 503)
        rows = self.app.state.query_log.rows()
        self.assertEqual([row["outcome"] for row in rows], [OUTCOME_OFF_TOPIC, OUTCOME_LLM_UNAVAILABLE])
        self.assertEqual(rows[1]["route_input_tokens"], FAKE_INPUT_TOKENS)
        self.assertEqual(rows[1]["answer_input_tokens"], 0)

    def test_a_logging_failure_never_fails_the_ask(self):
        self.app = self.build_app(query_log=BrokenQueryLog())
        with self.assertLogs("api.api_app", level="ERROR") as logs:
            response = self.ask(scripted_router(["hw_datasheets"]))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["query_id"])
        self.assertIn("query log", "\n".join(logs.output))

    def test_judge_tokens_join_the_ask_row_or_get_their_own(self):
        self.llm.replies = ["route reply", "GPIO17 doubles as a UART pin [1].", judge_reply()]
        with TestClient(self.app) as client:
            self.ingest_both(client)
            with patch("agent.agent_router.route", side_effect=scripted_router(["hw_datasheets"])):
                asked = client.post("/ask", json={"question": DATASHEET_QUESTION}).json()
            body = {"question": DATASHEET_QUESTION, "answer": asked["answer"],
                    "sources": [{key: s[key] for key in ("number", "chunk_id", "cited")} for s in asked["sources"]]}
            attached = client.post("/evaluate/answer", json=dict(body, query_id=asked["query_id"])).json()
            alone = client.post("/evaluate/answer", json=body).json()
            unknown = client.post("/evaluate/answer", json=dict(body, query_id=9999)).json()
            invalid = client.post("/evaluate/answer", json=dict(body, query_id=0))
        self.assertEqual(attached["query_id"], asked["query_id"])
        row = self.app.state.query_log.get(asked["query_id"])
        self.assertEqual((row["judge_input_tokens"], row["judge_output_tokens"]),
                         (FAKE_INPUT_TOKENS, FAKE_OUTPUT_TOKENS))
        self.assertAlmostEqual(row["estimated_cost_usd"], 3 * CALL_COST)
        for result in (alone, unknown):
            judge_row = self.app.state.query_log.get(result["query_id"])
            self.assertEqual((judge_row["kind"], judge_row["judge_input_tokens"]), (KIND_JUDGE, FAKE_INPUT_TOKENS))
        self.assertEqual(len(self.app.state.query_log.rows()), 3)
        self.assertCanonicalError(invalid, 400, "validation_failed")


class TestUsageEndpoint(OperationsApiTestCase):
    def test_usage_reports_totals_per_kb_ingestion_prices_and_the_latest_eval(self):
        run = {"commit": "abc1234", "label": "RERANK-ON", "results": [{"id": "q01"}],
               "summary": {"questions": 1, "routing_accuracy": 1.0, "hit_at_5": 1.0, "context_recall": 1.0,
                           "faithfulness": 5.0, "answer_relevancy": 4.0, "judged": True, "total_tokens": 10,
                           "judge_tokens": 4}}
        self.write(os.path.join("runs", "eval_20261201_215050.json"), json.dumps(run))
        with TestClient(self.app) as client:
            self.ingest_both(client)
            with patch("agent.agent_router.route", side_effect=scripted_router(["hw_datasheets"])):
                client.post("/ask", json={"question": DATASHEET_QUESTION})
            self.disable(client, "it_policies")
            response = client.get("/usage")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["all_time"]["queries"], 1)
        self.assertEqual(body["all_time"]["tokens_by_step"]["answer"],
                         {"input_tokens": FAKE_INPUT_TOKENS, "output_tokens": FAKE_OUTPUT_TOKENS})
        self.assertAlmostEqual(body["all_time"]["cost_per_query_usd"], 2 * CALL_COST)
        # "now" is AGE_DAYS ahead, so the question was asked before "today".
        self.assertEqual(body["today"]["queries"], 0)
        per_kb = {entry["kb_id"]: entry for entry in body["per_kb"]}
        self.assertEqual(per_kb["hw_datasheets"]["all_time"]["queries"], 1)
        self.assertEqual(per_kb["it_policies"]["all_time"]["queries"], 0)
        self.assertFalse(per_kb["it_policies"]["enabled"])
        ingestion = {entry["kb_id"]: entry for entry in body["ingestion"]}
        for kb_id in KB_IDS:
            self.assertEqual((ingestion[kb_id]["documents"], ingestion[kb_id]["model_tokens"]), (1, 0))
            self.assertGreaterEqual(ingestion[kb_id]["chunks"], 1)
        self.assertIn("locally", body["ingestion_note"])
        self.assertEqual(body["prices"]["source"], "https://example.test/pricing")
        self.assertIn("free tier", body["price_note"])
        self.assertEqual((body["latest_eval"]["label"], body["latest_eval"]["hit_at_5"]), ("RERANK-ON", 1.0))
        self.assertEqual(body["recent_queries"][0]["question"], DATASHEET_QUESTION)

    def test_usage_without_queries_or_eval_numbers(self):
        with TestClient(self.app) as client:
            body = client.get("/usage").json()
        self.assertEqual(body["all_time"]["queries"], 0)
        self.assertIsNone(body["all_time"]["cost_per_query_usd"])
        self.assertIsNone(body["latest_eval"])
        self.assertEqual(body["recent_queries"], [])


class TestProvenance(OperationsApiTestCase):
    def test_documents_carry_source_url_ingested_at_age_and_stale_flag(self):
        with TestClient(self.app) as client:
            policy_id, datasheet_id = self.ingest_both(client)
            documents = {d["document_id"]: d for d in client.get("/documents").json()["documents"]}
            one = client.get("/documents/" + datasheet_id).json()
        datasheet, policy = documents[datasheet_id], documents[policy_id]
        self.assertEqual(datasheet["source_url"], GPIO_URL)
        self.assertIsNone(policy["source_url"])  # blank in the manifest
        self.assertEqual(datasheet["ingested_at"], datasheet["completed_at"])
        self.assertEqual((datasheet["age_days"], datasheet["stale"]), (AGE_DAYS, True))
        self.assertEqual({key: one[key] for key in ("source_url", "ingested_at", "age_days", "stale")},
                         {key: datasheet[key] for key in ("source_url", "ingested_at", "age_days", "stale")})

    def test_not_stale_within_the_threshold_and_null_until_ingested(self):
        self.operations_config.stale_days = AGE_DAYS + 1
        with TestClient(self.app) as client:
            _policy_id, datasheet_id = self.ingest_both(client)
            datasheet = client.get("/documents/" + datasheet_id).json()
        self.assertFalse(datasheet["stale"])
        record = {"kb_id": "hw_datasheets", "original_filename": "gpio.md", "ingestion_status": "queued",
                  "completed_at": None}
        from operations.operations_provenance import ManifestSourceUrls, document_provenance
        provenance = document_provenance(record, ManifestSourceUrls(self.operations_config.manifest_path),
                                         datetime.now(timezone.utc), 180)
        self.assertEqual(provenance, {"source_url": GPIO_URL, "ingested_at": None, "age_days": None, "stale": None})

    def test_ask_sources_carry_provenance(self):
        body = self.ask(scripted_router(["hw_datasheets"])).json()
        self.assertTrue(body["sources"])
        for source in body["sources"]:
            self.assertEqual((source["source_url"], source["age_days"], source["stale"]), (GPIO_URL, AGE_DAYS, True))
            self.assertTrue(source["ingested_at"].endswith("Z"))


class TestThreeOrMoreKbs(OperationsApiTestCase):
    def setUp(self):
        super().setUp()
        config = make_config()
        config.allowed_kb_ids = KB_IDS + ("hr_handbook",)
        self.kb_infos = dict(KB_INFOS, hr_handbook=HR_INFO)
        self.app = self.build_app(config=config, kb_infos=self.kb_infos)

    def test_scripted_fallback_over_three_kbs_is_accepted(self):
        response = self.ask(scripted_router(list(self.kb_infos), "routing failed", fallback=True))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["routing_fallback"])
        self.assertEqual(body["kb_ids"], list(self.kb_infos))

    def test_real_router_fallback_with_three_kbs_searches_all_of_them(self):
        self.llm.replies = ["not json", "GPIO17 doubles as a UART pin [1]."]
        with TestClient(self.app) as client:
            self.ingest_both(client)
            with self.assertLogs("agent.agent_router", level="WARNING"):
                response = client.post("/ask", json={"question": DATASHEET_QUESTION})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["routing_fallback"])
        self.assertEqual(body["kb_ids"], ["it_policies", "hw_datasheets", "hr_handbook"])
        self.assertFalse(body["no_answer"])

    def test_three_kbs_without_fallback_still_break_the_contract(self):
        with TestClient(self.app) as client:
            with patch("agent.agent_router.route", side_effect=scripted_router(list(self.kb_infos))):
                with self.assertLogs("api.api_app", level="ERROR"):
                    response = client.post("/ask", json={"question": DATASHEET_QUESTION})
        body = self.assertCanonicalError(response, 500, "internal_failure")
        self.assertIn("more than 2", body["details"])

    def test_fallback_skips_a_disabled_kb(self):
        self.llm.replies = ["not json", "GPIO17 doubles as a UART pin [1]."]
        with TestClient(self.app) as client:
            self.ingest_both(client)
            self.disable(client, "it_policies")
            with self.assertLogs("agent.agent_router", level="WARNING"):
                body = client.post("/ask", json={"question": DATASHEET_QUESTION}).json()
        self.assertEqual(body["kb_ids"], ["hw_datasheets", "hr_handbook"])
        self.assertEqual(body["disabled_kb_ids"], ["it_policies"])


if __name__ == "__main__":
    unittest.main()
