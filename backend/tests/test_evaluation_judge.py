"""Judge Agent (F11): prompt, reply parsing, the one retry and judge_error. The LLM is a FakeLlm."""

import json
import os
import sys
import unittest

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(CURRENT_DIR), "app")
for path in (APP_DIR, CURRENT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

from agent_fakes import FakeLlm

from agent.agent_llm import LlmUnavailableError
from evaluation.evaluation_judge import (
    JUDGE_SYSTEM_INSTRUCTION,
    JUDGE_THINKING,
    InvalidJudgeReply,
    build_judge_prompt,
    chunks_to_judge,
    judge_answer,
    parse_judge_reply,
)

QUESTION = "How much flash does the Pico 2 have?"
ANSWER = "The Pico 2 has 4 MB of on-board QSPI flash [1]."
CHUNKS = [{"number": 1, "text": "RP2350A microcontroller with 4 MB flash", "document": "pico-2.pdf",
           "page_start": 4, "page_end": 4}]


def reply(faithfulness=5, answer_relevancy=4, claims=(), reason="Supported by [1]; answers the question."):
    return json.dumps({"faithfulness": faithfulness, "answer_relevancy": answer_relevancy,
                       "unsupported_claims": list(claims), "reason": reason})


class ParseJudgeReplyTest(unittest.TestCase):
    def test_valid_reply(self):
        parsed = parse_judge_reply(reply(4, 5, [" 4 MB is the RAM ", ""]))
        self.assertEqual(parsed, {"faithfulness": 4, "answer_relevancy": 5,
                                  "unsupported_claims": ["4 MB is the RAM"],
                                  "reason": "Supported by [1]; answers the question."})

    def test_code_fence_is_accepted(self):
        self.assertEqual(3, parse_judge_reply("```json\n" + reply(3) + "\n```")["faithfulness"])

    def test_missing_claims_means_none(self):
        text = json.dumps({"faithfulness": 5, "answer_relevancy": 5, "reason": "Fine."})
        self.assertEqual([], parse_judge_reply(text)["unsupported_claims"])

    def test_invalid_replies(self):
        cases = {
            "not json": "Faithfulness 5",
            "not an object": "[5, 4]",
            "score out of range": reply(faithfulness=6),
            "score zero": reply(answer_relevancy=0),
            "score as text": reply(faithfulness="5"),
            "score as float": reply(faithfulness=4.5),
            "score as bool": json.dumps({"faithfulness": True, "answer_relevancy": 5, "reason": "x"}),
            "missing score": json.dumps({"faithfulness": 5, "reason": "x"}),
            "claims not a list": json.dumps({"faithfulness": 5, "answer_relevancy": 5,
                                             "unsupported_claims": "none", "reason": "x"}),
            "claim not a string": json.dumps({"faithfulness": 5, "answer_relevancy": 5,
                                              "unsupported_claims": [1], "reason": "x"}),
            "blank reason": reply(reason="  "),
            "empty": "",
        }
        for name, text in cases.items():
            with self.subTest(name):
                with self.assertRaises(InvalidJudgeReply):
                    parse_judge_reply(text)


class BuildJudgePromptTest(unittest.TestCase):
    def test_prompt_has_question_numbered_chunks_reference_and_answer_in_order(self):
        prompt = build_judge_prompt(QUESTION, ANSWER, CHUNKS, expected_answer="4 MB.")
        self.assertIn("[1] (document: pico-2.pdf, page 4)\nRP2350A microcontroller with 4 MB flash", prompt)
        order = [prompt.index(part) for part in ("Question: ", "Source chunks:", "Reference answer: 4 MB.",
                                                 "Answer to evaluate:\n" + ANSWER)]
        self.assertEqual(order, sorted(order))

    def test_without_reference_or_chunks(self):
        prompt = build_judge_prompt(QUESTION, ANSWER, [])
        self.assertNotIn("Reference answer", prompt)
        self.assertIn("(no source chunks)", prompt)

    def test_page_ranges_and_missing_pages(self):
        chunks = [{"number": 2, "text": "a", "page_start": 14, "page_end": 15},
                  {"number": 3, "text": "b", "page_start": None, "page_end": None}]
        prompt = build_judge_prompt(QUESTION, ANSWER, chunks)
        self.assertIn("[2] (document: unknown, pages 14-15)", prompt)
        self.assertIn("[3] (document: unknown, no page numbers)", prompt)


class JudgeAnswerTest(unittest.TestCase):
    def test_valid_first_reply_is_one_call_with_the_judge_instruction(self):
        llm = FakeLlm(reply(5, 4))
        result = judge_answer(QUESTION, ANSWER, CHUNKS, llm, expected_answer="4 MB.")
        self.assertEqual((5, 4, None, 1), (result["faithfulness"], result["answer_relevancy"],
                                           result["judge_error"], result["attempts"]))
        self.assertEqual(1, len(llm.calls))
        prompt, system_instruction = llm.calls[0]
        self.assertEqual(JUDGE_SYSTEM_INSTRUCTION, system_instruction)
        self.assertIn("Reference answer: 4 MB.", prompt)
        self.assertEqual([JUDGE_THINKING], llm.thinking_levels)

    def test_invalid_reply_is_retried_once_with_the_reason(self):
        llm = FakeLlm("Looks good to me!", reply(3, 3))
        with self.assertLogs("evaluation.evaluation_judge", level="WARNING"):
            result = judge_answer(QUESTION, ANSWER, CHUNKS, llm, thinking="minimal")
        self.assertEqual((3, 3, None, 2), (result["faithfulness"], result["answer_relevancy"],
                                           result["judge_error"], result["attempts"]))
        self.assertEqual(2, len(llm.calls))
        self.assertNotIn("previous reply", llm.calls[0][0])
        self.assertIn("previous reply was not usable (the reply is not JSON)", llm.calls[1][0])
        self.assertEqual(["minimal", "minimal"], llm.thinking_levels)

    def test_two_invalid_replies_give_judge_error_not_an_exception(self):
        llm = FakeLlm("nope", reply(faithfulness=9), reply(5, 5))
        with self.assertLogs("evaluation.evaluation_judge", level="WARNING"):
            result = judge_answer(QUESTION, ANSWER, CHUNKS, llm)
        self.assertEqual(2, len(llm.calls))
        self.assertIsNone(result["faithfulness"])
        self.assertIsNone(result["answer_relevancy"])
        self.assertIsNone(result["reason"])
        self.assertEqual([], result["unsupported_claims"])
        self.assertIn("faithfulness is not an integer", result["judge_error"])
        self.assertEqual(2, result["attempts"])

    def test_llm_unavailable_propagates(self):
        llm = FakeLlm(LlmUnavailableError("busy"))
        with self.assertRaises(LlmUnavailableError):
            judge_answer(QUESTION, ANSWER, CHUNKS, llm)


class ChunksToJudgeTest(unittest.TestCase):
    def test_cited_sources_only(self):
        sources = [{"number": 1, "cited": False}, {"number": 2, "cited": True}]
        self.assertEqual([{"number": 2, "cited": True}], chunks_to_judge(sources))

    def test_every_source_when_nothing_is_cited(self):
        sources = [{"number": 1, "cited": False}, {"number": 2, "cited": False}]
        self.assertEqual(sources, chunks_to_judge(sources))
        self.assertEqual([], chunks_to_judge([]))


if __name__ == "__main__":
    unittest.main()
