"""POST /evaluate/answer (F11) through TestClient: chunk lookup, judge result, judge_error and LLM errors.

Documents go through the real upload endpoint and worker (fake embedder,
in-memory Chroma); /ask produces the sources the judge is called with. The LLM
is always a FakeLlm.
"""

import json
import os
import sys
import unittest

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(CURRENT_DIR), "app")
for path in (APP_DIR, CURRENT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from fastapi.testclient import TestClient
from unittest.mock import patch

from test_api_ask import DATASHEET_QUESTION, AskApiTestCase, scripted_router

from agent.agent_llm import LlmError, LlmUnavailableError
from evaluation.evaluation_judge import JUDGE_SYSTEM_INSTRUCTION

ANSWER = "GPIO17 doubles as a UART pin [1]."


def judge_reply(faithfulness=5, answer_relevancy=4, reason="Supported by [1]."):
    return json.dumps({"faithfulness": faithfulness, "answer_relevancy": answer_relevancy,
                       "unsupported_claims": [], "reason": reason})


class EvaluateAnswerApiTest(AskApiTestCase):
    def ask_then_judge(self, *judge_replies, body_overrides=None):
        """Ask the datasheet question (route + answer calls), then POST its answer and sources to the judge."""
        self.llm.replies = ["route reply", ANSWER] + list(judge_replies)
        with TestClient(self.app) as client:
            self.ingest_both(client)
            with patch("agent.agent_router.route", side_effect=scripted_router(["hw_datasheets"])):
                asked = client.post("/ask", json={"question": DATASHEET_QUESTION}).json()
            body = {"question": DATASHEET_QUESTION, "answer": asked["answer"],
                    "sources": [{key: s[key] for key in ("number", "chunk_id", "cited")} for s in asked["sources"]]}
            body.update(body_overrides or {})
            return asked, client.post("/evaluate/answer", json=body)

    def test_scores_the_answer_against_the_full_text_of_the_cited_chunk(self):
        asked, response = self.ask_then_judge(judge_reply(5, 4), body_overrides={"expected_answer": "GPIO17."})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual((5, 4, "Supported by [1].", None),
                         (body["faithfulness"], body["answer_relevancy"], body["reason"], body["judge_error"]))
        cited = [s["chunk_id"] for s in asked["sources"] if s["cited"]]
        self.assertEqual(cited, body["judged_chunk_ids"])
        self.assertEqual([], body["missing_chunk_ids"])
        self.assertEqual(["judge"], [call["step"] for call in body["usage"]["calls"]])
        self.assertEqual(100, body["usage"]["input_tokens"])

        prompt, system_instruction = self.llm.calls[2]
        self.assertEqual(JUDGE_SYSTEM_INSTRUCTION, system_instruction)
        self.assertIn("[1] (document: gpio.md, no page numbers)\n", prompt)
        self.assertIn("The input voltage range is 1.8 to 5.5 V.", prompt)  # full chunk text, not the snippet
        self.assertIn("Reference answer: GPIO17.", prompt)
        self.assertIn("Answer to evaluate:\n" + ANSWER, prompt)
        self.assertEqual("low", self.llm.thinking_levels[2])

    def test_invalid_judge_reply_twice_is_200_with_judge_error(self):
        with self.assertLogs("evaluation.evaluation_judge", level="WARNING"):
            _asked, response = self.ask_then_judge("not json", "still not json")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIsNone(body["faithfulness"])
        self.assertIn("not usable", body["judge_error"])
        self.assertEqual(2, len(body["usage"]["calls"]))

    def test_unknown_chunk_ids_are_listed_and_left_out(self):
        _asked, response = self.ask_then_judge(judge_reply(), body_overrides={
            "sources": [{"number": 1, "chunk_id": "gone-chunk", "cited": True}]})
        body = response.json()
        self.assertEqual(["gone-chunk"], body["missing_chunk_ids"])
        self.assertEqual([], body["judged_chunk_ids"])
        self.assertIn("(no source chunks)", self.llm.calls[2][0])

    def post(self, body, *replies):
        self.llm.replies = list(replies) or [judge_reply()]
        with TestClient(self.app) as client:
            return client.post("/evaluate/answer", json=body)

    def test_sources_are_optional(self):
        response = self.post({"question": "q?", "answer": "a."})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([], response.json()["judged_chunk_ids"])

    def test_blank_question_or_answer_is_400_without_a_call(self):
        for body in ({"question": " ", "answer": "a"}, {"question": "q", "answer": ""}):
            with self.subTest(body=body):
                response = self.post(body)
                self.assertCanonicalError(response, 400, "validation_failed")
        self.assertEqual([], self.llm.calls)

    def test_llm_unavailable_is_503_with_retry_after(self):
        with self.assertLogs("api.api_app", level="WARNING"):
            response = self.post({"question": "q", "answer": "a"}, LlmUnavailableError("busy"))
        self.assertCanonicalError(response, 503, "llm_unavailable")
        self.assertEqual("30", response.headers["retry-after"])

    def test_other_llm_error_is_500(self):
        with self.assertLogs("api.api_app", level="ERROR"):
            response = self.post({"question": "q", "answer": "a"}, LlmError("bad key"))
        self.assertCanonicalError(response, 500, "internal_failure")


if __name__ == "__main__":
    unittest.main()
