"""Ask page, in both views: a question goes to POST /ask.

Customer view: the answer first, one routing line ("Routed to ... — why"), and the cited sources with document,
page and link. Admin view: the same, plus latency, token usage and every source with its ranks.

Each source shows its RRF rank and, when the cross-encoder re-ranked the RRF candidates (F7), its
re-ranked position, for example "RRF #13 → #1".

"Judge this answer" (F11) sends the answer and its sources to POST /evaluate/answer and shows the Judge
Agent's Faithfulness and Answer Relevancy scores with its reason. The /ask's query_id goes along, so the judge's
tokens and cost land on the same query log row (F12).

Each source says when its document was ingested ("ingested 12 days ago", flagged stale past
FRESHNESS_STALE_DAYS) and links its public source URL when MANIFEST.md has one (F13).
"""

import time

import streamlit as st

import ui_api_client
import ui_messages
import ui_view
from ui_api_client import ApiClientError

OUTCOME_KEY = "ask_outcome"
JUDGE_BUTTON_KEY = "ask_judge"
QUESTION_KEY = "ask_question"
EXAMPLE_KEY = "ask_example"
MAX_QUESTION_CHARS = 2000
CUSTOMER_SPINNER = "Finding the answer..."
ADMIN_SPINNER = "Routing, searching both indexes, re-ranking, then writing a grounded answer..."
# Clicking one fills the question box (docs/DEMO_SCRIPT.md uses the first, second and fourth).
EXAMPLE_QUESTIONS = {
    "Pico W chip + hotel Wi-Fi rule": "For a customer demo, which wireless chip does the Pico W use, and must "
                                      "confidential data be encrypted when sent over a hotel wireless network?",
    "Who approves data in a criminal case": "Who has to approve a request for a user's data in a criminal "
                                            "investigation at UT Dallas?",
    "Pico 2 flash size": "How much on-board QSPI flash does the Raspberry Pi Pico 2 have?",
    "Banana bread?": "What is a good recipe for banana bread?",
}


def escape_markdown(text):
    """Keep '$' literal: st.markdown would render text between two of them as LaTeX."""
    return (text or "").replace("$", "\\$")


def page_label(page_start, page_end):
    if page_start is None:
        return "no page"
    if page_end is None or page_end == page_start:
        return "p. {0}".format(page_start)
    return "p. {0}–{1}".format(page_start, page_end)


def ordered_sources(sources):
    """Cited sources first, each group in the answer's [n] order."""
    return sorted(sources, key=lambda source: (not source["cited"], source["number"]))


def rank_label(source):
    """'RRF #13 → #1' for a re-ranked source, 'RRF #3' without re-ranking, '' if the API sent no rank."""
    rrf_rank = source.get("rrf_rank")
    if rrf_rank is None:
        return ""
    if source.get("rerank_score") is None:
        return "RRF #{0}".format(rrf_rank)
    return "RRF #{0} → #{1}".format(rrf_rank, source["number"])


def source_title(source, kb_names):
    parts = [
        "[{0}] {1}".format(source["number"], source["document"]),
        page_label(source.get("page_start"), source.get("page_end")),
        kb_names.get(source["kb_id"], source["kb_id"]),
        "Cited" if source["cited"] else "Not cited",
    ]
    rank = rank_label(source)
    if rank:
        parts.append(rank)
    return " · ".join(parts)


def rerank_note(rerank):
    """(level, text) describing how the sources were ordered, or None for an API without re-ranking info."""
    if not rerank:
        return None
    if rerank.get("applied"):
        return ("caption", "Re-ranked: the cross-encoder ({0}) scored the top {1} RRF results in {2:,.0f} ms and "
                           "kept the best {3}. \"RRF #a → #b\" shows how each source moved.".format(
                               rerank.get("model"), rerank.get("candidates"), rerank.get("latency_ms") or 0,
                               rerank.get("top_n")))
    if rerank.get("error"):
        return ("warning", "Re-ranking failed, so the sources are in RRF order.")
    if not rerank.get("enabled"):
        return ("caption", "Re-ranking is off (RERANK_ENABLED=false): the sources are in RRF order.")
    return None


def ingested_label(source):
    """'ingested today', 'ingested 1 day ago', 'ingested 200 days ago (stale)'; '' without an age (F13)."""
    days = source.get("age_days")
    if days is None:
        return ""
    if days == 0:
        text = "ingested today"
    else:
        text = "ingested {0} day{1} ago".format(days, "" if days == 1 else "s")
    return text + (" (stale)" if source.get("stale") else "")


def source_caption(source):
    parts = []
    ingested = ingested_label(source)
    if ingested:
        parts.append(ingested[0].upper() + ingested[1:])
    if source.get("rerank_score") is not None:
        parts.append("Re-rank score {0:.2f}".format(source["rerank_score"]))
    parts.append("Chunk {0}".format(source["chunk_id"]))
    return " · ".join(parts)


def source_link(source):
    """A Markdown link to the document's public source, or None when MANIFEST.md has no URL for it (F13)."""
    url = source.get("source_url")
    if not url:
        return None
    return "[Source document]({0})".format(url.replace(")", "%29").replace(" ", "%20"))


def badges(result, fallback=True):
    """Outcome badges; fallback=False leaves out the routing fallback, which only the Admin view shows."""
    found = []
    if result["off_topic"]:
        found.append(":orange-badge[Off-topic]")
    if fallback and result["routing_fallback"]:
        found.append(":red-badge[Routing fell back to all KBs]")
    if result.get("all_kbs_disabled"):
        found.append(":red-badge[Every knowledge base is disabled]")
    elif result["no_answer"] and not result["off_topic"]:
        found.append(":gray-badge[No answer in the knowledge base]")
    return found


def show_judge(verdict):
    """The Judge Agent's scores and reason, or why there are none."""
    if "error" in verdict:
        level, text = verdict["error"]
        (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)
        return
    if verdict["judge_error"]:
        st.warning("The judge's reply couldn't be used, so there are no scores. Try again. ("
                   + escape_markdown(verdict["judge_error"]) + ")")
        return
    columns = st.columns(2)
    columns[0].metric("Faithfulness", "{0} / 5".format(verdict["faithfulness"]),
                      help="Are the answer's claims supported by the chunks it cites?")
    columns[1].metric("Answer relevancy", "{0} / 5".format(verdict["answer_relevancy"]),
                      help="Does the answer address the question?")
    st.caption("Judge's reason: " + escape_markdown(verdict["reason"]))
    if verdict["unsupported_claims"]:
        claims = "\n".join("- " + escape_markdown(claim) for claim in verdict["unsupported_claims"])
        st.markdown("Claims the sources don't support:\n" + claims)
    usage = verdict.get("usage") or {}
    st.caption("Judge used {0:,} input and {1:,} output tokens in {2} call(s).".format(
        usage.get("input_tokens", 0), usage.get("output_tokens", 0), len(usage.get("calls", []))))


def judge_section(outcome, client):
    """A "Judge this answer" button under an on-topic answer; the verdict stays until the next question."""
    result = outcome["result"]
    if result["off_topic"]:
        return
    if st.button("Judge this answer", key=JUDGE_BUTTON_KEY):
        with st.spinner("The Judge Agent is scoring the answer..."):
            try:
                outcome["judge"] = client.evaluate_answer(outcome["question"], result["answer"], result["sources"],
                                                          query_id=result.get("query_id"))
            except ApiClientError as exc:
                outcome["judge"] = {"error": ui_messages.client_error_text(exc)}
    if "judge" in outcome:
        show_judge(outcome["judge"])


def routing_line(result, kb_names):
    """One line: the routed KBs as a badge, outcome badges, the switched-off KBs, then the router's reason."""
    routed = ", ".join(kb_names.get(kb_id, kb_id) for kb_id in result["kb_ids"]) or "no knowledge base"
    parts = [":blue-badge[Routed to {0}]".format(routed)] + customer_badges(result, kb_names)
    reason = escape_markdown(result["route_reason"])
    return " ".join(parts) + (" — " + reason if reason else "")


def customer_badges(result, kb_names):
    """Off-topic, every KB disabled or no answer, and which KBs were switched off; no routing internals."""
    found = badges(result, fallback=False)
    disabled = result.get("disabled_kb_ids") or []
    if disabled and not result.get("all_kbs_disabled"):
        found.append(":orange-badge[Not searched, switched off: {0}]".format(
            ", ".join(kb_names.get(kb_id, kb_id) for kb_id in disabled)))
    return found


def cited_title(source):
    return "[{0}] {1} · {2}".format(source["number"], source["document"],
                                    page_label(source.get("page_start"), source.get("page_end")))


def table_snippet(snippet):
    """Put a table chunk's rows back on their own lines.

    The API collapses a snippet's whitespace, so 'Table from x.pdf, page 1 | A | B | | --- | --- | | 1 | 2 |' arrives
    on one line. The separator row gives the column count; every row is that many cells plus the empty gap between
    two pipes. Anything that doesn't have that shape is returned unchanged.
    """
    start = snippet.find("|")
    if start < 0:
        return snippet
    caption, cells = snippet[:start].strip(), snippet[start:].split("|")[1:]
    dashes = [index for index, cell in enumerate(cells) if cell.strip() and set(cell.strip()) <= set("-:")]
    columns = dashes[0] - 1 if dashes else 0
    if columns < 1 or cells[columns].strip() or dashes[:columns] != list(range(columns + 1, 2 * columns + 1)):
        return snippet
    lines = [caption] if caption else []
    for row_start in range(0, len(cells), columns + 1):
        row = [cell.strip() for cell in cells[row_start:row_start + columns]]
        if any(row):
            lines.append("| " + " | ".join(row) + (" |" if len(row) == columns else ""))
    return "\n".join(lines)


def show_snippet(source):
    """A table chunk is Markdown table text: one row per line in monospace keeps its columns readable."""
    if source.get("chunk_type") == "table":
        st.code(table_snippet(source["snippet"]), language="markdown", wrap_lines=True)
    else:
        st.markdown(escape_markdown(source["snippet"]))


def show_customer_result(result, kb_names):
    """The answer as the main element, the routing on one line, and only the sources the answer cites."""
    st.markdown(routing_line(result, kb_names))
    with st.container(border=True):
        st.markdown(escape_markdown(result["answer"]))
    cited = [source for source in ordered_sources(result["sources"]) if source["cited"]]
    if cited:
        st.subheader("Sources")
        for source in cited:
            with st.expander(cited_title(source)):
                show_snippet(source)
                link = source_link(source)
                if link:
                    st.markdown(link)


def use_example():
    """Put the chosen example in the question box, then clear the choice so it can be picked again."""
    choice = st.session_state.get(EXAMPLE_KEY)
    if choice in EXAMPLE_QUESTIONS:
        st.session_state[QUESTION_KEY] = EXAMPLE_QUESTIONS[choice]
    st.session_state[EXAMPLE_KEY] = None


def show_result(result, latency_seconds, kb_names, outcome=None, client=None):
    routed = ", ".join(kb_names.get(kb_id, kb_id) for kb_id in result["kb_ids"]) or "no knowledge base"
    st.markdown(" ".join([":blue-badge[Routed to {0}]".format(routed)] + badges(result)))
    st.caption("Why: " + escape_markdown(result["route_reason"]))
    disabled = result.get("disabled_kb_ids") or []
    if disabled:
        st.caption("Not searched, disabled on the Operations page: "
                   + ", ".join(kb_names.get(kb_id, kb_id) for kb_id in disabled))

    with st.container(border=True):
        st.subheader("Answer")
        st.markdown(escape_markdown(result["answer"]))
        if outcome is not None:
            judge_section(outcome, client)

    usage = result["usage"]
    columns = st.columns(4)
    columns[0].metric("Latency", "{0:.1f} s".format(latency_seconds), border=True)
    columns[1].metric("Input tokens", "{0:,}".format(usage["input_tokens"]), border=True)
    columns[2].metric("Output tokens", "{0:,}".format(usage["output_tokens"]), border=True)
    columns[3].metric("LLM calls", len(usage["calls"]), border=True)

    sources = result["sources"]
    if sources:
        cited = sum(1 for source in sources if source["cited"])
        st.subheader("Sources ({0} shown to the model, {1} cited)".format(len(sources), cited))
        note = rerank_note(result.get("rerank"))
        if note is not None:
            (st.warning if note[0] == "warning" else st.caption)(note[1])
        for source in ordered_sources(sources):
            with st.expander(source_title(source, kb_names)):
                st.markdown(escape_markdown(source["snippet"]))
                st.caption(source_caption(source))
                link = source_link(source)
                if link:
                    st.markdown(link)

    st.subheader("Token usage per call")
    st.dataframe([{
        "Step": call["step"], "Model": call["model"],
        "Input tokens": call["input_tokens"], "Output tokens": call["output_tokens"],
    } for call in usage["calls"]], hide_index=True, width="stretch")


client = ui_api_client.get_client()
admin = ui_view.is_admin()
st.title("Ask")

try:
    kbs = client.list_kbs()
except ApiClientError:
    # The KB names only label the result; /ask itself reports a problem with the API.
    kbs = []
kb_names = {kb["kb_id"]: kb["name"] for kb in kbs}

st.pills("Try one", options=list(EXAMPLE_QUESTIONS), key=EXAMPLE_KEY, on_change=use_example,
         help="Fills the question box with an example; edit it or press Ask.")
with st.form("ask_form"):
    question = st.text_area("Question", max_chars=MAX_QUESTION_CHARS, key=QUESTION_KEY, height=80,
                            placeholder="For example: What are the board dimensions of the Pico?")
    submitted = st.form_submit_button("Ask", type="primary")
if submitted:
    if not question.strip():
        st.warning("Type a question first.")
    else:
        started = time.perf_counter()
        with st.spinner(ADMIN_SPINNER if admin else CUSTOMER_SPINNER, show_time=True):
            try:
                outcome = {"result": client.ask(question.strip())}
            except ApiClientError as exc:
                outcome = {"error": ui_messages.client_error_text(exc)}
        outcome["question"] = question.strip()
        outcome["latency"] = time.perf_counter() - started
        st.session_state[OUTCOME_KEY] = outcome

outcome = st.session_state.get(OUTCOME_KEY)
if outcome is None:
    covered = " and ".join(kb_names.values()) or "the knowledge bases"
    st.info("Ask a question about {0}. You don't pick a knowledge base: the question is routed for you.".format(
        covered))
else:
    if "error" in outcome:
        level, text = outcome["error"]
        (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)
    elif admin:
        show_result(outcome["result"], outcome["latency"], kb_names, outcome=outcome, client=client)
    else:
        show_customer_result(outcome["result"], kb_names)
