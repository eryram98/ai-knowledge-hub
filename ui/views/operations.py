"""Operations page (F12): KB on/off switches, token and cost totals, a per-KB table and the cost of each query.

Quality and cost are shown together: the latest eval numbers (from the newest full eval run, or PROGRESS.md) sit
next to the estimated cost per question, so a cheaper setup can't be judged without its quality, or the other way
round. Costs are estimates at the paid-tier prices in config/model_prices.json; the Gemini free tier this project
uses is billed $0.
"""

import streamlit as st

import ui_api_client
import ui_messages
from ui_api_client import ApiClientError

PERIOD_KEY = "ops_period"
TOGGLE_RESULT_KEY = "ops_toggle_result"
PERIODS = {"today": "Today", "all_time": "All time"}
STEPS = ("route", "answer", "judge")
OUTCOME_LABELS = {
    "answered": "Answered", "no_answer": "No answer", "off_topic": "Off-topic",
    "all_kbs_disabled": "Every KB disabled", "llm_unavailable": "LLM busy", "llm_error": "LLM error",
    "judged": "Judge only",
}


def format_usd(value):
    """'$0.000412' for small amounts, '$1.2345' otherwise, '—' when unknown."""
    if value is None:
        return "—"
    return "${0:.6f}".format(value) if abs(value) < 0.01 else "${0:,.4f}".format(value)


def format_seconds(milliseconds):
    return "—" if milliseconds is None else "{0:.1f} s".format(milliseconds / 1000.0)


def format_share(value):
    return "—" if value is None else "{0:.0f}%".format(value * 100)


def format_score(value):
    return "—" if value is None else "{0:.2f} / 5".format(value)


def toggle_key(kb_id):
    return "ops_kb_enabled_" + kb_id


def set_kb_enabled(client, kb):
    """Toggle callback: store the new flag through the API; on failure keep the message (the next run resyncs)."""
    enabled = st.session_state[toggle_key(kb["kb_id"])]
    try:
        client.set_kb_enabled(kb["kb_id"], enabled)
        st.session_state[TOGGLE_RESULT_KEY] = ("success", "{0} is now {1}.".format(
            kb["name"], "enabled" if enabled else "disabled: the router and search skip it"))
    except ApiClientError as exc:
        level, text = ui_messages.client_error_text(exc)
        st.session_state[TOGGLE_RESULT_KEY] = (level, "Couldn't change {0}. {1}".format(kb["name"], text))


def show_toggle_result():
    result = st.session_state.pop(TOGGLE_RESULT_KEY, None)
    if result is None:
        return
    level, text = result
    {"success": st.success, ui_messages.LEVEL_WARNING: st.warning}.get(level, st.error)(text)


def quality_metrics(latest_eval):
    """(label, value) pairs for the quality numbers of the latest eval."""
    return [
        ("Routing accuracy", format_share(latest_eval.get("routing_accuracy"))),
        ("Hit@5", format_share(latest_eval.get("hit_at_5"))),
        ("Context recall", "—" if latest_eval.get("context_recall") is None
         else "{0:.2f}".format(latest_eval["context_recall"])),
        ("Faithfulness", format_score(latest_eval.get("faithfulness"))),
        ("Answer relevancy", format_score(latest_eval.get("answer_relevancy"))),
    ]


def eval_source_text(latest_eval):
    """Where the quality numbers come from, in one line."""
    label = latest_eval.get("label") or "unlabelled run"
    questions = latest_eval.get("questions")
    where = ("eval run file {0}".format(latest_eval.get("file")) if latest_eval.get("source") == "eval_run"
             else "the newest row of docs/PROGRESS.md")
    return "Latest eval: {0}, {1}{2}, commit {3}, from {4}.".format(
        label, latest_eval.get("run_at") or "date unknown",
        ", {0} questions".format(questions) if questions else "", latest_eval.get("commit") or "unknown", where)


def per_kb_rows(usage, period):
    rows = []
    for entry in usage["per_kb"]:
        figures = entry[period]
        rows.append({
            "Knowledge base": entry["name"], "Enabled": entry["enabled"], "Queries": figures["queries"],
            "Input tokens": figures["input_tokens"], "Output tokens": figures["output_tokens"],
            "Est. cost": format_usd(figures["estimated_cost_usd"]),
            "Cost per query": format_usd(figures["cost_per_query_usd"]),
            "Avg latency": format_seconds(figures["average_latency_ms"]),
        })
    unrouted = usage["unrouted"][period]
    rows.append({
        "Knowledge base": "None (off-topic or every KB disabled)", "Enabled": None, "Queries": unrouted["queries"],
        "Input tokens": unrouted["input_tokens"], "Output tokens": unrouted["output_tokens"],
        "Est. cost": format_usd(unrouted["estimated_cost_usd"]),
        "Cost per query": format_usd(unrouted["cost_per_query_usd"]),
        "Avg latency": format_seconds(unrouted["average_latency_ms"]),
    })
    return rows


def step_rows(figures):
    return [{"Step": step, "Input tokens": figures["tokens_by_step"][step]["input_tokens"],
             "Output tokens": figures["tokens_by_step"][step]["output_tokens"]} for step in STEPS]


def ingestion_rows(usage):
    return [{"Knowledge base": entry["name"], "Documents ready": entry["documents"], "Chunks": entry["chunks"],
             "Table chunks": entry["table_chunks"], "Model tokens": entry["model_tokens"],
             "Est. cost": format_usd(entry["estimated_cost_usd"])} for entry in usage["ingestion"]]


def recent_rows(usage, kb_names):
    return [{
        "Asked (UTC)": (entry["asked_at"] or "").replace("T", " ").replace("Z", ""),
        "Question": entry["question"],
        "Routed to": ", ".join(kb_names.get(kb_id, kb_id) for kb_id in entry["kb_ids"]) or "—",
        "Outcome": OUTCOME_LABELS.get(entry["outcome"], entry["outcome"]),
        "Input tokens": entry["input_tokens"], "Output tokens": entry["output_tokens"],
        "Est. cost": format_usd(entry["estimated_cost_usd"]),
        "Latency": format_seconds(entry["total_latency_ms"]),
    } for entry in usage["recent_queries"]]


def price_rows(prices):
    return [{"Model": name, "Input per 1M tokens": format_usd(entry["input_usd_per_million"]),
             "Output per 1M tokens": format_usd(entry["output_usd_per_million"]), "Note": entry.get("note") or ""}
            for name, entry in prices["models"].items()]


client = ui_api_client.get_client()
st.title("Operations")
st.caption("The control room: how good the answers are, what they cost, and a switch for each knowledge base.")

try:
    kbs = client.list_kbs()
except ApiClientError as exc:
    level, text = ui_messages.client_error_text(exc)
    (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)
    st.stop()
kb_names = {kb["kb_id"]: kb["name"] for kb in kbs}

st.subheader("Knowledge bases")
st.caption("A disabled knowledge base keeps its documents and still takes uploads, but the router doesn't offer it "
           "and search skips it. With every one disabled, Ask answers \"not in the knowledge base\" without an LLM "
           "call.")
show_toggle_result()
for kb in kbs:
    # The API is the source of truth: the switch shows the stored flag on every run.
    st.session_state[toggle_key(kb["kb_id"])] = kb.get("enabled", True)
    st.toggle(kb["name"], key=toggle_key(kb["kb_id"]), help=kb["description"], on_change=set_kb_enabled,
              args=(client, kb))

try:
    usage = client.usage()
except ApiClientError as exc:
    level, text = ui_messages.client_error_text(exc)
    (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)
    st.stop()

st.subheader("Quality and cost")
latest = usage.get("latest_eval")
all_time = usage["all_time"]
with st.container(border=True):
    if latest is None:
        st.info("No eval numbers yet. Run scripts\\run_eval.py --judge to get quality numbers to read the cost "
                "against.")
    else:
        with st.container(horizontal=True):
            for label, value in quality_metrics(latest):
                st.metric(label, value, border=True)
            st.metric("Est. cost per question (eval)", format_usd(latest.get("estimated_cost_per_question_usd")),
                      border=True, help="Route, answer and judge calls of the eval run, at the prices below. "
                                        "Empty for runs made before per-call tokens were recorded.")
            st.metric("Est. cost per /ask (live)", format_usd(all_time["cost_per_query_usd"]), border=True,
                      help="All questions in the query log, including judge calls made on them.")
        st.caption(eval_source_text(latest))
    st.caption(usage["price_note"])

st.subheader("Usage")
period = st.segmented_control("Period", options=list(PERIODS), format_func=PERIODS.get, default="today",
                              key=PERIOD_KEY) or "today"
figures = usage[period]
with st.container(horizontal=True):
    st.metric("Questions", "{0:,}".format(figures["queries"]), border=True)
    st.metric("Input tokens", "{0:,}".format(figures["input_tokens"]), border=True)
    st.metric("Output tokens", "{0:,}".format(figures["output_tokens"]), border=True)
    st.metric("Est. cost", format_usd(figures["estimated_cost_usd"]), border=True)
    st.metric("Cost per question", format_usd(figures["cost_per_query_usd"]), border=True)
    st.metric("Avg latency", format_seconds(figures["average_latency_ms"]), border=True)
notes = []
if period == "today":
    notes.append("Today started {0} UTC (local midnight).".format(usage["today_since"].replace("T", " ")
                                                                  .replace("Z", "")))
if figures["judge_only_calls"]:
    notes.append("{0} judge call(s) not tied to a question are in the tokens and cost.".format(
        figures["judge_only_calls"]))
if figures["errors"]:
    notes.append("{0} question(s) ended in an LLM error.".format(figures["errors"]))
if figures["unpriced_rows"]:
    notes.append("{0} row(s) used a model without a price; their cost is left out.".format(figures["unpriced_rows"]))
if notes:
    st.caption(" ".join(notes))

st.markdown("**Per knowledge base**")
st.dataframe(per_kb_rows(usage, period), hide_index=True, width="stretch", alt="Usage per knowledge base",
             column_config={"Enabled": st.column_config.CheckboxColumn("Enabled")})
st.caption("A question routed to two knowledge bases counts in both rows, so the rows can add up to more than the "
           "total.")

st.markdown("**Tokens per LLM step**")
st.dataframe(step_rows(figures), hide_index=True, width="stretch", alt="Tokens per LLM step")

st.markdown("**Ingestion**")
st.dataframe(ingestion_rows(usage), hide_index=True, width="stretch", alt="Ingestion figures per knowledge base")
st.caption(usage["ingestion_note"])

st.subheader("Cost per query")
recent = recent_rows(usage, kb_names)
if recent:
    st.dataframe(recent, hide_index=True, width="stretch", alt="Recent questions with tokens, cost and latency",
                 column_config={"Question": st.column_config.TextColumn(width="large")})
    st.caption("The newest {0} entries of the query log.".format(len(recent)))
else:
    st.info("No questions asked yet. Ask one on the Ask page.")

with st.expander("Model prices used for the estimates"):
    prices = usage["prices"]
    st.dataframe(price_rows(prices), hide_index=True, width="stretch", alt="Model prices per 1M tokens")
    st.caption("Source: {0}, checked {1}. {2}".format(prices.get("source"), prices.get("checked_on"),
                                                      prices.get("tier") or ""))
