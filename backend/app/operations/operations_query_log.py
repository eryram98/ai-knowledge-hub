"""SQLite query log (F12): one row per /ask, with tokens per LLM call, latency and estimated cost.

Rows live in the same database file as the status repository, in a table of
their own (created if missing, so an existing dev DB needs no reseed).

kind "ask" is one POST /ask. A Judge Agent call (POST /evaluate/answer) that
names the /ask's query_id adds its tokens and cost to that row; without a
query_id it gets a row of its own with kind "judge". Query counts and average
latency count "ask" rows only; tokens and cost count every row.

kb_ids is the routed KBs (empty for an off-topic question or when every KB is
disabled). A question routed to two KBs counts fully in both KBs' figures.
"""

import json
import os
import sqlite3
from datetime import datetime, timezone

KIND_ASK = "ask"
KIND_JUDGE = "judge"
STEPS = ("route", "answer", "judge")
# /ask outcomes.
OUTCOME_ANSWERED = "answered"
OUTCOME_NO_ANSWER = "no_answer"
OUTCOME_OFF_TOPIC = "off_topic"
OUTCOME_ALL_DISABLED = "all_kbs_disabled"
OUTCOME_LLM_UNAVAILABLE = "llm_unavailable"
OUTCOME_LLM_ERROR = "llm_error"
OUTCOME_JUDGED = "judged"
DEFAULT_RECENT_LIMIT = 20
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_timestamp(moment=None):
    """'2026-12-01T17:00:00Z' for moment (an aware datetime) or now."""
    moment = moment if moment is not None else datetime.now(timezone.utc)
    return moment.astimezone(timezone.utc).strftime(TIMESTAMP_FORMAT)


def step_tokens(calls):
    """{"route_input_tokens": n, "route_output_tokens": n, ..., "judge_output_tokens": n} summed per step."""
    tokens = {}
    for step in STEPS:
        step_calls = [call for call in calls if call.get("step") == step]
        tokens[step + "_input_tokens"] = sum(call.get("input_tokens") or 0 for call in step_calls)
        tokens[step + "_output_tokens"] = sum(call.get("output_tokens") or 0 for call in step_calls)
    return tokens


class SQLiteQueryLog(object):
    """Each operation owns its connection, so the API's worker threads can use it."""

    def __init__(self, database_path, prices):
        if not database_path or database_path == ":memory:":
            raise ValueError("database_path must be a persistent file path")
        self.database_path = os.path.abspath(database_path)
        self.prices = prices
        os.makedirs(os.path.dirname(self.database_path), exist_ok=True)
        connection = self._connect()
        try:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS query_log (
                    query_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    asked_at TEXT NOT NULL,
                    question TEXT NOT NULL,
                    kb_ids_json TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    calls_json TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    rerank_latency_ms REAL,
                    total_latency_ms REAL,
                    estimated_cost_usd REAL,
                    unpriced_models_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_query_log_asked_at ON query_log(asked_at);
            """)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _insert(self, kind, question, kb_ids, outcome, calls, rerank_latency_ms, total_latency_ms, asked_at):
        calls = [dict(call) for call in calls]
        cost, unpriced = self.prices.estimate(calls)
        connection = self._connect()
        try:
            with connection:
                cursor = connection.execute(
                    "INSERT INTO query_log (kind, asked_at, question, kb_ids_json, outcome, calls_json, "
                    "input_tokens, output_tokens, rerank_latency_ms, total_latency_ms, estimated_cost_usd, "
                    "unpriced_models_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (kind, asked_at or utc_timestamp(), question, json.dumps(list(kb_ids)), outcome,
                     json.dumps(calls), sum(call.get("input_tokens") or 0 for call in calls),
                     sum(call.get("output_tokens") or 0 for call in calls), rerank_latency_ms, total_latency_ms,
                     cost, json.dumps(unpriced)),
                )
            return cursor.lastrowid
        finally:
            connection.close()

    def record_ask(self, question, kb_ids, outcome, calls, rerank_latency_ms=None, total_latency_ms=None,
                   asked_at=None):
        """Log one /ask and return its query_id.

        calls: the UsageRecorder calls, [{step, model, input_tokens, output_tokens}].
        """
        return self._insert(KIND_ASK, question, kb_ids, outcome, calls, rerank_latency_ms, total_latency_ms,
                            asked_at)

    def record_judge(self, question, calls, total_latency_ms=None, asked_at=None):
        """Log a judge call that names no /ask; returns its query_id (a row of kind "judge")."""
        return self._insert(KIND_JUDGE, question, [], OUTCOME_JUDGED, calls, None, total_latency_ms, asked_at)

    def add_judge_calls(self, query_id, calls):
        """Add a judge call's tokens to an /ask row and re-estimate its cost; False if there is no such /ask row."""
        connection = self._connect()
        try:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute("SELECT calls_json FROM query_log WHERE query_id = ? AND kind = ?",
                                         (query_id, KIND_ASK)).fetchone()
                if row is None:
                    return False
                merged = json.loads(row["calls_json"]) + [dict(call) for call in calls]
                cost, unpriced = self.prices.estimate(merged)
                connection.execute(
                    "UPDATE query_log SET calls_json = ?, input_tokens = ?, output_tokens = ?, "
                    "estimated_cost_usd = ?, unpriced_models_json = ? WHERE query_id = ?",
                    (json.dumps(merged), sum(call.get("input_tokens") or 0 for call in merged),
                     sum(call.get("output_tokens") or 0 for call in merged), cost, json.dumps(unpriced), query_id),
                )
            return True
        finally:
            connection.close()

    def get(self, query_id):
        """One row as a dict (see _row), or None."""
        connection = self._connect()
        try:
            row = connection.execute("SELECT * FROM query_log WHERE query_id = ?", (query_id,)).fetchone()
            return _row(row) if row is not None else None
        finally:
            connection.close()

    def rows(self, since=None):
        """Every row asked at or after since (a UTC timestamp string; None means all), oldest first."""
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT * FROM query_log WHERE (? IS NULL OR asked_at >= ?) ORDER BY query_id", (since, since),
            ).fetchall()
            return [_row(row) for row in rows]
        finally:
            connection.close()

    def recent(self, limit=DEFAULT_RECENT_LIMIT):
        """The newest limit rows, newest first."""
        connection = self._connect()
        try:
            rows = connection.execute("SELECT * FROM query_log ORDER BY query_id DESC LIMIT ?", (limit,)).fetchall()
            return [_row(row) for row in rows]
        finally:
            connection.close()


def _row(row):
    """A query log row: query_id, kind, asked_at, question, kb_ids, outcome, calls, input_tokens, output_tokens,
    {route,answer,judge}_{input,output}_tokens, rerank_latency_ms, total_latency_ms, estimated_cost_usd,
    unpriced_models."""
    result = dict(row)
    result["kb_ids"] = json.loads(result.pop("kb_ids_json"))
    result["calls"] = json.loads(result.pop("calls_json"))
    result["unpriced_models"] = json.loads(result.pop("unpriced_models_json"))
    result.update(step_tokens(result["calls"]))
    return result
