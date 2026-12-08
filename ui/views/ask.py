"""Ask page, in both views: a question goes to POST /ask.

Customer view: the answer as the main element (first, in a labelled box; an off-topic or no-answer reply becomes one
plain line and the enabled knowledge bases to ask about), under it one routing line as a caption ("Routed to ... ·
why") with a badge for any switched-off knowledge base, then the cited sources with document, page and link (table
chunks in monospace).

Admin view: the same, plus a collapsed "Technical details" section: latency and tokens, the Judge, every source the
model saw (cited or not) with its RRF rank and re-ranked position (F7, for example "RRF #13 → #1"), re-rank score,
chunk id and ingestion age (F13, flagged stale past FRESHNESS_STALE_DAYS), and the tokens of each LLM call.

"Judge this answer" (F11) sends the answer and its sources to POST /evaluate/answer and shows the Judge Agent's
Faithfulness and Answer relevancy scores as badges, with its reason one click away. The /ask's query_id goes along,
so the judge's tokens and cost land on the same query log row (F12).
"""

import time

import streamlit as st

import ui_api_client
import ui_format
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


OFF_TOPIC_LINE = "That question is outside what the knowledge bases cover."
NO_ANSWER_LINE = "The knowledge bases don't contain this."


def answer_body(result, kbs):
    """The answer as Markdown. An off-topic or no-answer reply becomes one plain line and a bullet per enabled KB.

    Without the KB list (the API call failed) or with every KB switched off, the reply is shown as the API sent it.
    """
    enabled = [kb for kb in kbs if kb.get("enabled", True)]
    if not (result["off_topic"] or result["no_answer"]) or not enabled:
        return escape_markdown(result["answer"])
    bullets = ["- **{0}**: {1}".format(escape_markdown(kb.get("name") or kb["kb_id"]),
                                       escape_markdown(kb.get("description") or ""))
               for kb in enabled]
    return "\n".join([OFF_TOPIC_LINE if result["off_topic"] else NO_ANSWER_LINE, "", "You can ask about:", ""]
                     + bullets)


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


def rerank_note(rerank):
    """(level, text, help) describing how the sources were ordered, or None for an API without re-ranking info."""
    if not rerank:
        return None
    if rerank.get("applied"):
        return ("caption",
                "Re-ranked: the top {0} search results were scored again in {1:,.0f} ms and the best {2} kept. "
                "\"RRF #a → #b\" shows how each source moved.".format(
                    rerank.get("candidates"), rerank.get("latency_ms") or 0, rerank.get("top_n")),
                "Cross-encoder model: {0}. It reads the question and each chunk together.".format(
                    rerank.get("model")))
    if rerank.get("error"):
        return ("warning", "Re-ranking failed, so the sources are in RRF order.", None)
    if not rerank.get("enabled"):
        return ("caption", "Re-ranking is off (RERANK_ENABLED=false): the sources are in RRF order.", None)
    return None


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


def kb_list(kb_ids, kb_names):
    return ", ".join(kb_names.get(kb_id, kb_id) for kb_id in kb_ids)


def routing_line(result, kb_names, admin=False):
    """One line: the routed KBs as a badge, outcome badges, the switched-off KBs, then the router's reason."""
    parts = [":blue-badge[Routed to {0}]".format(kb_list(result["kb_ids"], kb_names) or "no knowledge base")]
    parts.extend(badges(result, fallback=admin))
    disabled = result.get("disabled_kb_ids") or []
    if disabled and not result.get("all_kbs_disabled"):
        parts.append(":orange-badge[Not searched, switched off: {0}]".format(kb_list(disabled, kb_names)))
    reason = escape_markdown(result["route_reason"])
    return " ".join(parts) + (" · " + reason if reason else "")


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
        # Plain text: Markdown highlighting paints the header row red, which reads like an error.
        st.code(table_snippet(source["snippet"]), language=None, wrap_lines=True)
    else:
        st.markdown(escape_markdown(source["snippet"]))


def show_answer(result, kbs, kb_names, admin):
    """What both views show: the answer first, the routing line under it as a caption, then the cited sources."""
    with st.container(border=True):
        st.caption("**Answer**")
        st.markdown(answer_body(result, kbs), anchors=False)
    st.caption(routing_line(result, kb_names, admin))
    cited = [source for source in ordered_sources(result["sources"]) if source["cited"]]
    if cited:
        st.subheader("Sources")
        for source in cited:
            with st.expander(cited_title(source)):
                show_snippet(source)
                link = source_link(source)
                if link:
                    st.markdown(link)


def score_badge(label, score):
    color = "green" if score >= 4 else "orange" if score == 3 else "red"
    return ":{0}-badge[{1} {2}/5]".format(color, label, score)


def show_judge(verdict, row):
    """The Judge Agent's scores as badges in the judge row, its reason in a popover; or why there are none."""
    if "error" in verdict:
        level, text = verdict["error"]
        (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)
        return
    if verdict["judge_error"]:
        st.warning("The judge's reply couldn't be used, so there are no scores. Try again. ("
                   + escape_markdown(verdict["judge_error"]) + ")")
        return
    found = [score_badge("Faithfulness", verdict["faithfulness"]),
             score_badge("Answer relevancy", verdict["answer_relevancy"])]
    claims = verdict["unsupported_claims"]
    if claims:
        found.append(":red-badge[{0} unsupported claim{1}]".format(len(claims), "" if len(claims) == 1 else "s"))
    row.markdown(" ".join(found), width="content",
                 help="Faithfulness: are the answer's claims supported by the chunks it cites? Answer relevancy: "
                      "does the answer address the question? 1 to 5.")
    with row.popover("Judge's reason", type="tertiary", icon=":material/info:"):
        st.markdown(escape_markdown(verdict["reason"]))
        if claims:
            st.markdown("Claims the sources don't support:\n"
                        + "\n".join("- " + escape_markdown(claim) for claim in claims))
        usage = verdict.get("usage") or {}
        st.caption("Judge used {0:,} input and {1:,} output tokens in {2} call(s).".format(
            usage.get("input_tokens", 0), usage.get("output_tokens", 0), len(usage.get("calls", []))))


def judge_section(outcome, client):
    """A "Judge this answer" button for an on-topic answer; the verdict stays until the next question."""
    result = outcome["result"]
    if result["off_topic"]:
        return
    row = st.container(horizontal=True, vertical_alignment="center")
    if row.button("Judge this answer", key=JUDGE_BUTTON_KEY, icon=":material/gavel:"):
        with row, st.spinner("The Judge Agent is scoring the answer...", show_time=True):
            try:
                outcome["judge"] = client.evaluate_answer(outcome["question"], result["answer"], result["sources"],
                                                          query_id=result.get("query_id"))
            except ApiClientError as exc:
                outcome["judge"] = {"error": ui_messages.client_error_text(exc)}
    if "judge" in outcome:
        show_judge(outcome["judge"], row)


def retrieval_rows(sources, kb_names):
    """Every source the model saw, cited ones first: where it came from and how it ranked."""
    return [{
        "#": source["number"],
        "Document": source["document"],
        "Page": page_label(source.get("page_start"), source.get("page_end")),
        "KB": kb_names.get(source["kb_id"], source["kb_id"]),
        "Cited": source["cited"],
        "Rank": rank_label(source),
        "Re-rank score": source.get("rerank_score"),
        "Chunk": source["chunk_id"],
        "Ingested": ui_format.days_ago(source.get("age_days"), source.get("stale")),
        "Snippet": source["snippet"],
    } for source in ordered_sources(sources)]


def show_technical_details(outcome, kb_names, client):
    """Admin view only, collapsed: judge, latency and tokens, the full retrieval list, and tokens per call."""
    result = outcome["result"]
    usage = result["usage"]
    with st.expander("Technical details", icon=":material/tune:"):
        judge_section(outcome, client)
        with st.container(horizontal=True):
            st.metric("Latency", "{0:.1f} s".format(outcome["latency"]), border=True)
            st.metric("Input tokens", "{0:,}".format(usage["input_tokens"]), border=True)
            st.metric("Output tokens", "{0:,}".format(usage["output_tokens"]), border=True)
            st.metric("LLM calls", len(usage["calls"]), border=True)
        disabled = result.get("disabled_kb_ids") or []
        if disabled:
            st.caption("Not searched, disabled on the Operations page: " + kb_list(disabled, kb_names))

        sources = result["sources"]
        if sources:
            cited = sum(1 for source in sources if source["cited"])
            st.markdown("**Retrieval: {0} sources shown to the model, {1} cited**".format(len(sources), cited))
            note = rerank_note(result.get("rerank"))
            if note is not None:
                level, text, help_text = note
                if level == "warning":
                    st.warning(text)
                else:
                    st.caption(text, help=help_text)
            st.dataframe(retrieval_rows(sources, kb_names), hide_index=True, width="stretch", placeholder="—",
                         alt="Every source the model saw, with its ranks, re-rank score and chunk id",
                         column_config={
                             "#": st.column_config.NumberColumn(width=40, pinned=True),
                             "Document": st.column_config.TextColumn(width="medium", pinned=True),
                             "Page": st.column_config.TextColumn(width=70),
                             "Cited": st.column_config.CheckboxColumn(width=60),
                             "Rank": st.column_config.TextColumn(
                                 "RRF → re-ranked", help="Position after the RRF merge → position after re-ranking"),
                             "Re-rank score": st.column_config.NumberColumn(format="%.2f", width=100),
                             "Chunk": st.column_config.TextColumn(width=120, help="Chunk id (hover a cell to read it)"),
                             "Ingested": st.column_config.TextColumn(width=110),
                             "Snippet": st.column_config.TextColumn(width="large"),
                         })

        st.markdown("**Tokens per call**")
        st.dataframe([{
            "Step": call["step"], "Model": call["model"],
            "Input tokens": call["input_tokens"], "Output tokens": call["output_tokens"],
        } for call in usage["calls"]], hide_index=True, width="stretch", alt="Tokens per LLM call")


def use_example():
    """Put the chosen example in the question box, then clear the choice so it can be picked again."""
    choice = st.session_state.get(EXAMPLE_KEY)
    if choice in EXAMPLE_QUESTIONS:
        st.session_state[QUESTION_KEY] = EXAMPLE_QUESTIONS[choice]
    st.session_state[EXAMPLE_KEY] = None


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
elif "error" in outcome:
    level, text = outcome["error"]
    (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)
else:
    show_answer(outcome["result"], kbs, kb_names, admin)
    if admin:
        show_technical_details(outcome, kb_names, client)
