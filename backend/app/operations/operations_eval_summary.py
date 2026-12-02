"""The latest eval quality numbers, shown beside the cost per query (F12).

Source, in order:
1. The newest run file in data/eval/runs/ (git-ignored, written by
   scripts/run_eval.py) that asked every question of the eval set. Partial runs
   (--tag, --ids) are skipped, so a table-only re-run never stands in for the
   whole set.
2. Otherwise the newest row of PROGRESS.md's "Evaluation numbers" table (for
   example on a fresh clone, which has no run files).

A run file written after F12 keeps each question's LLM calls, so its cost per
question can be estimated with the same prices as the query log; older run
files give null there.
"""

import glob
import json
import os
import re
from datetime import datetime

RUN_FILE_PATTERN = "eval_*.json"
RUN_FILE_NAME = re.compile(r"^eval_(\d{8}_\d{6})\.json$")
NUMBER_PATTERN = re.compile(r"^(\d+(?:\.\d+)?)\s*(%)?")
LABEL_PATTERN = re.compile(r"\*\*([^*]+)\*\*")
PROGRESS_HEADER_PREFIX = "| Date | Commit |"
SOURCE_RUN_FILE = "eval_run"
SOURCE_PROGRESS = "progress"


def eval_set_ids(path):
    """The question ids of the eval set (JSON Lines), or None if the file can't be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return {json.loads(line)["id"] for line in handle if line.strip()}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _run_time(file_name):
    match = RUN_FILE_NAME.match(file_name)
    if not match:
        return None
    return datetime.strptime(match.group(1), "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M")


def _cost_per_question(results, prices):
    """(mean estimated USD per question, questions priced) over results that kept their calls; (None, 0) if none."""
    costs = []
    for result in results:
        calls = result.get("calls")
        if not isinstance(calls, list) or not calls:
            continue
        cost, _unpriced = prices.estimate(calls)
        if cost is not None:
            costs.append(cost)
    return ((sum(costs) / len(costs)) if costs else None), len(costs)


def latest_run_file(runs_dir, required_ids, prices):
    """The summary of the newest run file that covers required_ids (any run if None), or None."""
    paths = sorted(glob.glob(os.path.join(runs_dir, RUN_FILE_PATTERN)), reverse=True)
    for path in paths:
        name = os.path.basename(path)
        if not RUN_FILE_NAME.match(name):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                run = json.load(handle)
            summary, results = run["summary"], run["results"]
            asked = {result["id"] for result in results}
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if required_ids is not None and not required_ids <= asked:
            continue
        questions = summary.get("questions") or len(results)
        ask_tokens = (summary.get("total_tokens") or 0) - (summary.get("judge_tokens") or 0)
        cost, priced = _cost_per_question(results, prices)
        return {
            "source": SOURCE_RUN_FILE, "file": name, "label": run.get("label"), "commit": run.get("commit"),
            "run_at": _run_time(name), "questions": questions,
            "routing_accuracy": summary.get("routing_accuracy"), "hit_at_5": summary.get("hit_at_5"),
            "context_recall": summary.get("context_recall"), "faithfulness": summary.get("faithfulness"),
            "answer_relevancy": summary.get("answer_relevancy"), "judged": bool(summary.get("judged")),
            "passed": summary.get("passed"),
            "ask_tokens_per_question": (ask_tokens / questions) if questions else None,
            "estimated_cost_per_question_usd": cost, "priced_questions": priced,
        }
    return None


def _number(cell):
    """0.86 from '86% (12/14)', 5.0 from '5.00 (n=14)', 0.89 from '**0.89**'; None for 'n/a' or text."""
    match = NUMBER_PATTERN.match(cell.replace("*", "").strip())
    if not match:
        return None
    value = float(match.group(1))
    return value / 100.0 if match.group(2) else value


def latest_progress_row(progress_path):
    """The newest Evaluation numbers row of PROGRESS.md, or None.

    Columns: Date | Commit | Eval set size | Routing accuracy | Hit@5 | Context recall | Faithfulness |
    Answer relevancy | Notes. The label is the first **bold** text in Notes.
    """
    try:
        with open(progress_path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return None
    for index, line in enumerate(lines):
        if not line.startswith(PROGRESS_HEADER_PREFIX):
            continue
        for row in lines[index + 2:]:
            if not row.startswith("|"):
                return None
            cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
            if len(cells) < 9 or not cells[0][:1].isdigit():
                continue
            label = LABEL_PATTERN.search(cells[8])
            questions = _number(cells[2])
            return {
                "source": SOURCE_PROGRESS, "file": os.path.basename(progress_path),
                "label": label.group(1) if label else None, "commit": cells[1].strip("`"), "run_at": cells[0],
                "questions": int(questions) if questions is not None else None,
                "routing_accuracy": _number(cells[3]), "hit_at_5": _number(cells[4]),
                "context_recall": _number(cells[5]), "faithfulness": _number(cells[6]),
                "answer_relevancy": _number(cells[7]), "judged": _number(cells[6]) is not None, "passed": None,
                "ask_tokens_per_question": None, "estimated_cost_per_question_usd": None, "priced_questions": 0,
            }
        return None
    return None


def latest_eval(runs_dir, eval_set_path, progress_path, prices):
    """The latest eval quality numbers (see the module docstring), or None if there are none."""
    return latest_run_file(runs_dir, eval_set_ids(eval_set_path), prices) or latest_progress_row(progress_path)
