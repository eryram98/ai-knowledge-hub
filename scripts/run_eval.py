"""Run the evaluation set through POST /ask and report the metrics of docs/SPEC.md section 5 (F6, F11).

    .venv\\Scripts\\python scripts\\run_eval.py                   (API must be running; asks before the LLM calls)
    .venv\\Scripts\\python scripts\\run_eval.py --judge --label BASELINE
    .venv\\Scripts\\python scripts\\run_eval.py --judge --tag table --repeat 2 --no-progress
        (F8: only the table questions, each asked twice, with a pass rate per question)

Per question it records whether routing was correct, hit@5 (every expected source document among the
first 5 sources), context recall (the share of expected sources among them), the latency and the tokens.
With --judge (off by default) each on-topic answer also goes to POST /evaluate/answer, and the Judge
Agent's Faithfulness and Answer Relevancy (1-5) are recorded; a judge failure is recorded, never fatal.
Each run of a question also gets passed (see passed()); with --repeat the summary shows a pass rate.
F7: each run records what re-ranking did (/ask's "rerank": on or off, applied, its latency) and every
source's RRF rank and re-rank score. Before the first question one POST /search (no LLM) loads the
embedder and the cross-encoder, so the recorded latencies are warm.

It prints a summary table, saves the run under data/eval/runs/ (git-ignored) and adds one row to the
Evaluation table in docs/PROGRESS.md.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import demo_common
from demo_common import ApiClient, ApiClientError

HIT_AT = 5
NO_KB = "none"
ROUTE_CALLS_PER_QUESTION = 1
ANSWER_CALLS_PER_ON_TOPIC_QUESTION = 1
JUDGE_CALLS_PER_ON_TOPIC_QUESTION = 1
# The judge retries an unusable reply once.
JUDGE_MAX_CALLS_PER_QUESTION = 2
TABLE_PLACEHOLDER_PREFIX = "| | | | | | | No runs yet"
PROGRESS_TABLE_PREFIX = "| Date | Commit | Eval set size"


def load_eval_set(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def expected_kbs(item):
    """The expected KB set: {} for "none", else a set of KB ids."""
    expected = item["expected_kb"]
    if expected == NO_KB:
        return set()
    return {expected} if isinstance(expected, str) else set(expected)


def expected_sources(item):
    source = item.get("expected_source")
    if source is None:
        return []
    return [source] if isinstance(source, str) else list(source)


def is_on_topic(item):
    return bool(expected_kbs(item))


def select_items(items, tag=None, repeat=1, ids=None):
    """The questions to ask, in order: only those with tag and in ids (if given), each repeated `repeat` times."""
    if repeat < 1:
        raise ValueError("repeat must be at least 1")
    chosen = [item for item in items if (tag is None or tag in item.get("tags", []))
              and (not ids or item["id"] in ids)]
    return [item for item in chosen for _run in range(repeat)]


def estimate_llm_calls(items, judge=False):
    """Calls without retries: one routing call each, plus an answer call (and a judge call) per on-topic question."""
    per_on_topic = ANSWER_CALLS_PER_ON_TOPIC_QUESTION + (JUDGE_CALLS_PER_ON_TOPIC_QUESTION if judge else 0)
    return sum(ROUTE_CALLS_PER_QUESTION + (per_on_topic if is_on_topic(i) else 0) for i in items)


def max_judge_retry_calls(items, judge=False):
    """Extra calls if every judge reply needed its one retry."""
    if not judge:
        return 0
    return sum(JUDGE_MAX_CALLS_PER_QUESTION - JUDGE_CALLS_PER_ON_TOPIC_QUESTION for i in items if is_on_topic(i))


def routing_correct(item, response):
    """The routed KB set equals the expected one. A fallback to every KB only counts if that is the expectation."""
    return set(response["kb_ids"]) == expected_kbs(item)


def top_documents(response, k=HIT_AT):
    return {source["document"] for source in response["sources"][:k]}


def hit_at_k(item, response, k=HIT_AT):
    """None for off-topic questions; else True when every expected source is among the first k sources."""
    wanted = expected_sources(item)
    if not wanted:
        return None
    found = top_documents(response, k)
    return all(name in found for name in wanted)


def context_recall(item, response, k=HIT_AT):
    """None for off-topic questions; else the share of expected sources among the first k sources' documents."""
    wanted = expected_sources(item)
    if not wanted:
        return None
    found = top_documents(response, k)
    return sum(1 for name in wanted if name in found) / len(wanted)


def total_tokens(response):
    usage = (response or {}).get("usage") or {}
    return (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)


def compact_sources(response):
    """What the run file keeps per source: enough to see where a chunk ranked before and after re-ranking."""
    return [{key: source.get(key) for key in ("number", "document", "page_start", "chunk_type", "rrf_rank",
                                              "rerank_score", "cited")}
            for source in (response or {}).get("sources") or []]


def rerank_fields(response):
    """rerank_enabled, rerank_applied and rerank_latency_ms from /ask's "rerank" (all None for an older API)."""
    info = (response or {}).get("rerank")
    if not isinstance(info, dict):
        return {"rerank_enabled": None, "rerank_applied": None, "rerank_latency_ms": None}
    return {"rerank_enabled": info.get("enabled"), "rerank_applied": info.get("applied"),
            "rerank_latency_ms": info.get("latency_ms")}


EMPTY_JUDGE = {"faithfulness": None, "answer_relevancy": None, "unsupported_claims": [], "judge_reason": None,
               "judge_error": None, "judge_tokens": 0, "judge_latency_seconds": None, "judge_calls": []}


def usage_calls(body):
    """The LLM calls [{step, model, input_tokens, output_tokens}] of an /ask or judge response ([] without usage).

    Kept per question in the run file, so the API can estimate the run's cost per question (F12).
    """
    calls = ((body or {}).get("usage") or {}).get("calls")
    return [dict(call) for call in calls] if isinstance(calls, list) else []


def judge_one(client, item, response, clock=time.monotonic):
    """The judge fields for one answered question. An API error becomes judge_error; it never raises.

    The /ask's query_id goes along, so the API logs the judge's tokens on that question's query log row (F12).
    """
    started = clock()
    try:
        verdict = client.evaluate_answer(item["question"], response["answer"], response["sources"],
                                         expected_answer=item.get("expected_answer"),
                                         query_id=response.get("query_id"))
    except ApiClientError as exc:
        return dict(EMPTY_JUDGE, judge_error="{0}: {1}".format(exc.code or exc.kind, exc.message),
                    judge_latency_seconds=clock() - started)
    return {
        "faithfulness": verdict.get("faithfulness"),
        "answer_relevancy": verdict.get("answer_relevancy"),
        "unsupported_claims": verdict.get("unsupported_claims") or [],
        "judge_reason": verdict.get("reason"),
        "judge_error": verdict.get("judge_error"),
        "judge_tokens": total_tokens(verdict),
        "judge_latency_seconds": clock() - started,
        "judge_calls": usage_calls(verdict),
    }


def evaluate(client, items, clock=time.monotonic, out=print, now=datetime.now, judge=False, pause_seconds=0.0,
             sleep=time.sleep):
    """Ask every question once (and judge each on-topic answer if judge). Errors are recorded, not raised.

    pause_seconds waits between questions, to stay under the free tier's requests-per-minute limit.
    """
    results = []
    for index, item in enumerate(items):
        if index and pause_seconds > 0:
            sleep(pause_seconds)
        started = clock()
        result = {"id": item["id"], "question": item["question"], "expected_kb": item["expected_kb"],
                  "expected_source": item.get("expected_source"), "tags": item.get("tags", []), "error": None,
                  "asked_at": now().strftime("%H:%M:%S")}
        result.update(EMPTY_JUDGE)
        try:
            response = client.ask(item["question"])
        except ApiClientError as exc:
            missed = None if not expected_sources(item) else False
            result.update(error="{0}: {1}".format(exc.code or exc.kind, exc.message), routed_kb=None,
                          routing_correct=False, hit=missed, context_recall=None if missed is None else 0.0,
                          tokens=0, latency_seconds=clock() - started, routing_fallback=False, no_answer=None,
                          answer=None, source_documents=[], models=[], sources=[])
            result.update(rerank_fields(None))
        else:
            result.update(
                routed_kb=response["kb_ids"], routing_correct=routing_correct(item, response),
                hit=hit_at_k(item, response), context_recall=context_recall(item, response),
                tokens=total_tokens(response), latency_seconds=clock() - started,
                routing_fallback=response["routing_fallback"], no_answer=response["no_answer"],
                answer=response["answer"], source_documents=[s["document"] for s in response["sources"][:HIT_AT]],
                models=sorted({c["model"] for c in (response.get("usage") or {}).get("calls", [])}),
                sources=compact_sources(response))
            result.update(rerank_fields(response))
            if judge and is_on_topic(item):
                result.update(judge_one(client, item, response, clock=clock))
        result["calls"] = (usage_calls(response) if result["error"] is None else []) + result.pop("judge_calls")
        result["passed"] = passed(result, judge)
        results.append(result)
        out(format_row(result))
    return results


PASS_MIN_SCORE = 4


def passed(result, judge=False):
    """One run of one question passes when it was routed right, had no error and, if on topic, found every
    expected source in the top 5 and answered (no no-answer reply); with the judge, faithfulness and answer
    relevancy must also be at least PASS_MIN_SCORE. Retrieval is deterministic, the answer model is not,
    so --repeat reports how often each question passes."""
    if result["error"] or not result["routing_correct"]:
        return False
    if result["hit"] is None:  # off topic: routing to no KB is the whole job
        return True
    if not result["hit"] or result["no_answer"]:
        return False
    if judge:
        return all(result[key] is not None and result[key] >= PASS_MIN_SCORE
                   for key in ("faithfulness", "answer_relevancy"))
    return True


def pass_rates(results):
    """{question id: {"passes": n, "runs": m}} in first-asked order."""
    rates = {}
    for result in results:
        entry = rates.setdefault(result["id"], {"passes": 0, "runs": 0})
        entry["runs"] += 1
        entry["passes"] += 1 if result.get("passed") else 0
    return rates


def format_row(result):
    routed = "error" if result["routed_kb"] is None else ("+".join(result["routed_kb"]) or "none")
    hit = {None: "n/a", True: "hit", False: "MISS"}[result["hit"]]
    recall = "  -" if result["context_recall"] is None else "{0:.1f}".format(result["context_recall"])
    if result["judge_error"]:
        judged = "  judge ERROR " + result["judge_error"]
    elif result["faithfulness"] is not None:
        judged = "  faith {0} rel {1}".format(result["faithfulness"], result["answer_relevancy"])
    else:
        judged = ""
    if result.get("rerank_applied"):
        judged = "  rerank {0:.0f} ms".format(result["rerank_latency_ms"] or 0) + judged
    return "{0} {8}  route {1:<4} ({2:<28}) hit@{3} {4:<4} recall {9} {5:>5.1f} s {6:>6} tok{10}{7}".format(
        result["id"], "ok" if result["routing_correct"] else "WRONG", routed, HIT_AT, hit,
        result["latency_seconds"], result["tokens"], "  ERROR " + result["error"] if result["error"] else "",
        result["asked_at"], recall, judged)


def _mean(values):
    values = [value for value in values if value is not None]
    return (sum(values) / len(values)) if values else None


def _group(results):
    """{hits, on_topic, hit_at_5, context_recall} for a set of results."""
    on_topic = [r for r in results if r["hit"] is not None]
    hits = sum(1 for r in on_topic if r["hit"])
    return {"on_topic": len(on_topic), "hits": hits,
            "hit_at_5": (hits / len(on_topic)) if on_topic else None,
            "context_recall": _mean(r["context_recall"] for r in on_topic)}


def summarize(results, judge=False):
    latencies = [r["latency_seconds"] for r in results]
    summary = {
        "questions": len(results),
        "routing_correct": sum(r["routing_correct"] for r in results),
        "routing_accuracy": sum(r["routing_correct"] for r in results) / len(results),
        "total_tokens": sum(r["tokens"] + r["judge_tokens"] for r in results),
        "judge_tokens": sum(r["judge_tokens"] for r in results),
        "median_latency_seconds": statistics.median(latencies),
        "max_latency_seconds": max(latencies),
        "errors": sum(1 for r in results if r["error"]),
        "first_asked_at": results[0]["asked_at"],
        "last_asked_at": results[-1]["asked_at"],
        "judged": judge,
    }
    summary.update(_group(results))
    tags = sorted({tag for r in results for tag in r.get("tags", [])})
    summary["by_tag"] = {tag: _group([r for r in results if tag in r.get("tags", [])]) for tag in tags}
    summary["pass_rates"] = pass_rates(results)
    summary.update(rerank_summary(results))
    summary["passed"] = sum(1 for r in results if r.get("passed"))
    if judge:
        scored = [r for r in results if r["faithfulness"] is not None]
        summary.update(
            judged_questions=len(scored),
            judge_errors=sum(1 for r in results if r["judge_error"]),
            faithfulness=_mean(r["faithfulness"] for r in scored),
            answer_relevancy=_mean(r["answer_relevancy"] for r in scored),
        )
    return summary


def rerank_summary(results):
    """Re-ranking over a run: on/off/mixed, how many runs it was applied to, and its median and max latency."""
    enabled = {r.get("rerank_enabled") for r in results if r.get("rerank_enabled") is not None}
    latencies = [r["rerank_latency_ms"] for r in results if r.get("rerank_applied") and
                 r.get("rerank_latency_ms") is not None]
    mode = "unknown" if not enabled else ("mixed" if len(enabled) > 1 else ("on" if True in enabled else "off"))
    return {"rerank": mode, "rerank_applied": sum(1 for r in results if r.get("rerank_applied")),
            "rerank_latency_median_ms": statistics.median(latencies) if latencies else None,
            "rerank_latency_max_ms": max(latencies) if latencies else None}


def rerank_label(summary):
    """'on, applied 14/15, median 412 ms (max 655 ms)', 'off', or 'unknown' (an API without F7)."""
    mode = summary.get("rerank", "unknown")
    if mode in ("off", "unknown"):
        return mode
    text = "{0}, applied {1}/{2}".format(mode, summary["rerank_applied"], summary["questions"])
    if summary.get("rerank_latency_median_ms") is not None:
        text += ", median {0:.0f} ms (max {1:.0f} ms)".format(summary["rerank_latency_median_ms"],
                                                             summary["rerank_latency_max_ms"])
    return text


def _share(value, numerator=None, denominator=None):
    if value is None:
        return "n/a"
    if numerator is None:
        return "{0:.2f}".format(value)
    return "{0:.0%} ({1}/{2})".format(value, numerator, denominator)


def summary_table(summary):
    """The run's numbers as aligned text lines: overall, per tag, and the judge's averages."""
    rows = [("Metric", "Value"),
            ("Routing accuracy", _share(summary["routing_accuracy"], summary["routing_correct"],
                                        summary["questions"])),
            ("Hit@{0}".format(HIT_AT), _share(summary["hit_at_5"], summary["hits"], summary["on_topic"])),
            ("Context recall", _share(summary["context_recall"]))]
    for tag, group in summary["by_tag"].items():
        if group["on_topic"]:
            rows.append(("  {0}: hit@{1} / recall".format(tag, HIT_AT), "{0} / {1}".format(
                _share(group["hit_at_5"], group["hits"], group["on_topic"]), _share(group["context_recall"]))))
    if summary.get("judged"):
        rows.append(("Faithfulness (1-5)", _score_label(summary["faithfulness"], summary)))
        rows.append(("Answer relevancy (1-5)", _score_label(summary["answer_relevancy"], summary)))
        rows.append(("Judge errors", str(summary["judge_errors"])))
    rows.append(("Passed runs", "{0} of {1}".format(summary["passed"], summary["questions"])))
    if any(rate["runs"] > 1 for rate in summary["pass_rates"].values()):
        for question_id, rate in summary["pass_rates"].items():
            rows.append(("  {0} pass rate".format(question_id), "{0}/{1}".format(rate["passes"], rate["runs"])))
    rows.append(("Re-ranking", rerank_label(summary)))
    rows.append(("Tokens (judge)", "{0} ({1})".format(summary["total_tokens"], summary["judge_tokens"])))
    rows.append(("Latency median / max", "{0:.1f} s / {1:.1f} s".format(
        summary["median_latency_seconds"], summary["max_latency_seconds"])))
    rows.append(("Errors", str(summary["errors"])))
    width = max(len(name) for name, _value in rows)
    return ["{0:<{1}}  {2}".format(name, width, value) for name, value in rows]


def _score_label(value, summary):
    if value is None:
        return "n/a"
    return "{0:.2f} (n={1})".format(value, summary["judged_questions"])


def progress_row(summary, run_date, commit, label=None):
    hit = "n/a" if summary["hit_at_5"] is None else _share(summary["hit_at_5"], summary["hits"],
                                                           summary["on_topic"])
    recall = _share(summary["context_recall"])
    if summary.get("judged"):
        faithfulness = _score_label(summary["faithfulness"], summary)
        relevancy = _score_label(summary["answer_relevancy"], summary)
    else:
        faithfulness = relevancy = "not run"
    notes = []
    if label:
        notes.append("**{0}**".format(label))
    table = summary["by_tag"].get("table")
    if table and table["on_topic"]:
        notes.append("table questions hit@{0} {1}".format(HIT_AT, _share(table["hit_at_5"], table["hits"],
                                                                         table["on_topic"])))
    if summary.get("rerank", "unknown") != "unknown":
        notes.append("re-rank " + rerank_label(summary))
    notes.append("{0} tokens{1}; latency median {2:.1f} s, max {3:.1f} s; asked {4}-{5} local".format(
        summary["total_tokens"],
        " ({0} judge)".format(summary["judge_tokens"]) if summary.get("judged") else "",
        summary["median_latency_seconds"], summary["max_latency_seconds"],
        summary["first_asked_at"], summary["last_asked_at"]))
    if summary["errors"]:
        notes.append("{0} question(s) errored".format(summary["errors"]))
    if summary.get("judged") and summary["judge_errors"]:
        notes.append("{0} judge error(s)".format(summary["judge_errors"]))
    return "| {0} | {1} | {2} | {3} | {4} | {5} | {6} | {7} | {8} |".format(
        run_date, commit, summary["questions"],
        _share(summary["routing_accuracy"], summary["routing_correct"], summary["questions"]),
        hit, recall, faithfulness, relevancy, "; ".join(notes))


def add_progress_row(progress_text, row):
    """Insert row under the Evaluation numbers table header (newest first), dropping the 'No runs yet' line."""
    lines = progress_text.split("\n")
    header = next(i for i, line in enumerate(lines) if line.startswith(PROGRESS_TABLE_PREFIX))
    lines = [line for line in lines if not line.startswith(TABLE_PLACEHOLDER_PREFIX)]
    lines.insert(header + 2, row)
    return "\n".join(lines)


def git_commit_label(repo_root=demo_common.REPO_ROOT):
    """Short HEAD hash, with -dirty when tracked files have uncommitted changes."""
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo_root, capture_output=True,
                              text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=repo_root,
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return head + ("-dirty" if dirty else "")


def save_run(results, summary, commit, runs_dir=demo_common.EVAL_RUNS_DIR, label=None):
    os.makedirs(runs_dir, exist_ok=True)
    path = os.path.join(runs_dir, "eval_{0}.json".format(datetime.now().strftime("%Y%m%d_%H%M%S")))
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"commit": commit, "label": label, "summary": summary, "results": results}, handle, indent=2,
                  ensure_ascii=False)
    return path


def warm_up(client, query, out=print):
    """One POST /search (no LLM) so the embedder and cross-encoder are loaded before the timed questions.

    Prints what re-ranking did; a failure is printed, never raised (the questions show the real error).
    """
    try:
        body = client.search(query)
    except ApiClientError as exc:
        out("Warm-up /search failed ({0}); latencies of the first question include model loading.".format(
            exc.message))
        return None
    info = body.get("rerank") if isinstance(body, dict) else None
    if not isinstance(info, dict):
        out("Warm-up /search done (this API reports no re-ranking).")
    elif info.get("applied"):
        out("Warm-up /search done: re-ranking on, first call {0:.0f} ms (includes loading the cross-encoder)."
            .format(info.get("latency_ms") or 0))
    elif info.get("error"):
        out("Warm-up /search: re-ranking FAILED ({0}); /ask will use the RRF order.".format(
            info["error"].get("details")))
    else:
        out("Warm-up /search done: re-ranking {0}.".format("on" if info.get("enabled") else "off"))
    return info


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="don't ask before making the LLM calls")
    parser.add_argument("--judge", action="store_true",
                        help="also score each on-topic answer with the Judge Agent (one more LLM call each)")
    parser.add_argument("--label", help="a name for the run in the PROGRESS row, for example BASELINE")
    parser.add_argument("--api-url", default=demo_common.DEFAULT_API_URL)
    parser.add_argument("--eval-set", default=demo_common.EVAL_SET_PATH)
    parser.add_argument("--no-progress", action="store_true", help="don't add a row to docs/PROGRESS.md")
    parser.add_argument("--tag", help="only the questions with this tag, for example table")
    parser.add_argument("--repeat", type=int, default=1,
                        help="ask each question this many times and report its pass rate (default 1)")
    parser.add_argument("--ids", help="only these question ids, comma-separated (for example to re-ask the "
                                      "questions a rate limit broke)")
    parser.add_argument("--pause", type=float, default=0.0,
                        help="seconds to wait between questions (free-tier rate limit; default 0)")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    ids = {part.strip() for part in (args.ids or "").split(",") if part.strip()}

    items = select_items(load_eval_set(args.eval_set), tag=args.tag, repeat=args.repeat, ids=ids)
    if not items:
        print("No questions match{0}{1}.".format(" tag {0!r}".format(args.tag) if args.tag else "",
                                                 " ids {0}".format(", ".join(sorted(ids))) if ids else ""))
        return 1
    client = ApiClient(args.api_url)
    try:
        client.list_kbs()
    except ApiClientError as exc:
        print("The API at {0} didn't answer: {1}".format(args.api_url, exc.message))
        return 1
    calls = estimate_llm_calls(items, judge=args.judge)
    retries = max_judge_retry_calls(items, judge=args.judge)
    print("{0} question run(s){1} through POST /ask{2}: {3} LLM calls planned{4} (more if the provider "
          "retries).".format(
        len(items), " ({0} each x{1})".format(len(items) // args.repeat, args.repeat) if args.repeat > 1 else "",
        " and POST /evaluate/answer" if args.judge else "", calls,
        ", up to {0} if every judge reply needs its retry".format(calls + retries) if retries else ""))
    if not demo_common.confirm("Run?", args.yes):
        print("Cancelled; no LLM calls were made.")
        return 1

    warm_up(client, items[0]["question"])
    results = evaluate(client, items, judge=args.judge, pause_seconds=args.pause)
    summary = summarize(results, judge=args.judge)
    commit = git_commit_label()
    print("")
    for line in summary_table(summary):
        print(line)
    print("Saved " + save_run(results, summary, commit, demo_common.EVAL_RUNS_DIR, label=args.label))
    if not args.no_progress:
        with open(demo_common.PROGRESS_PATH, encoding="utf-8", newline="") as handle:
            text = handle.read()
        newline = "\r\n" if "\r\n" in text else "\n"
        row = progress_row(summary, date.today().isoformat(), commit, label=args.label)
        updated = add_progress_row(text.replace("\r\n", "\n"), row)
        with open(demo_common.PROGRESS_PATH, "w", encoding="utf-8", newline="") as handle:
            handle.write(updated.replace("\n", newline))
        print("Added a row to docs/PROGRESS.md")
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
