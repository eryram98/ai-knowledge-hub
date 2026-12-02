"""Real cross-encoder (F7). Skipped unless RUN_MODEL_TESTS=1: downloads ~90 MB once.

Run once by hand (PowerShell, repo root):
    $env:RUN_MODEL_TESTS='1'
    .venv\\Scripts\\python -m unittest discover -s backend\\tests -p test_retrieval_reranker_model.py
"""

import os
import subprocess
import sys
import unittest

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from retrieval.retrieval_reranker import CROSS_ENCODER_MODEL_NAME, CrossEncoderReranker, rerank

RUN_MODEL_TESTS = os.environ.get("RUN_MODEL_TESTS") == "1"

# The q04 case from docs/TABLE_CHALLENGE.md, shortened: the approvals table against policy prose that shares
# the question's words ("user", "data", "request") without answering it.
QUESTION = "Who has to approve a request for a user's data in a criminal investigation at UT Dallas?"
TABLE_CHUNK = (
    "Table from Process_UserData.pdf, page 1\n"
    "| Purpose | User(s) involved | Authorized requestor | Authorized approver | Additional requirements |\n"
    "| --- | --- | --- | --- | --- |\n"
    "| Legal issues (Litigation hold, etc.) | Any | UTD Attorney or UT System OGC | None needed | "
    "Document chain of custody |\n"
    "| Criminal investigation | Any | UTD Police | UTD Attorney | Document chain of custody |\n"
)
POLICY_CHUNK = (
    "Users of university information resources must protect user data. A request to access data must be "
    "made through the data owner, and users must report suspected misuse of data to the Information "
    "Security Office."
)
OFF_TOPIC_CHUNK = "The Raspberry Pi Pico runs from a supply voltage between 1.8 V and 5.5 V."

OFFLINE_SCRIPT = (
    "import sys; sys.path.insert(0, {app_dir!r});"
    "from retrieval.retrieval_reranker import CrossEncoderReranker;"
    "print(len(CrossEncoderReranker().score('q', ['a', 'b'])))"
)


@unittest.skipUnless(RUN_MODEL_TESTS, "set RUN_MODEL_TESTS=1 to load the real cross-encoder")
class TestCrossEncoderModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reranker = CrossEncoderReranker()

    def test_model_name(self):
        self.assertEqual(self.reranker.model_name, CROSS_ENCODER_MODEL_NAME)
        self.assertEqual(CROSS_ENCODER_MODEL_NAME, "cross-encoder/ms-marco-MiniLM-L-6-v2")

    def test_the_answering_table_outranks_prose_that_only_shares_words(self):
        candidates = [{"chunk_id": name, "text": text} for name, text in
                      (("policy", POLICY_CHUNK), ("pico", OFF_TOPIC_CHUNK), ("table", TABLE_CHUNK))]
        result = rerank(self.reranker, QUESTION, candidates, 3)
        self.assertEqual(result[0]["chunk_id"], "table")
        self.assertEqual(result[0]["rrf_rank"], 3)
        self.assertEqual(result[-1]["chunk_id"], "pico")
        scores = [hit["rerank_score"] for hit in result]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_loads_from_the_cache_with_hf_hub_offline(self):
        self.reranker.score("warm", ["the model is now in the cache"])
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        completed = subprocess.run([sys.executable, "-c", OFFLINE_SCRIPT.format(app_dir=APP_DIR)], env=env,
                                   capture_output=True, text=True, timeout=300)
        self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        self.assertEqual(completed.stdout.strip().splitlines()[-1], "2")


if __name__ == "__main__":
    unittest.main()
