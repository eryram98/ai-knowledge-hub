"""Documents page (Admin view): KB overview, a self-refreshing status table, each document's chunking strategy, and
one "Manage documents" section with Upload and Delete tabs.

F13: the status table says when each document was last updated (its ingestion age, flagged stale past
FRESHNESS_STALE_DAYS) and links its source URL from data/corpus/MANIFEST.md. F12: a switched-off KB is marked in the
overview (the switches are on the Operations page).
"""

from datetime import datetime

import streamlit as st

import ui_api_client
import ui_format
import ui_messages
from ui_api_client import ApiClientError

# The status table refreshes this often while any document is queued or processing.
POLL_SECONDS = 2
POLLING_KEY = "docs_polling"
UPLOAD_RESULT_KEY = "docs_upload_result"
DELETE_RESULT_KEY = "docs_delete_result"
BUSY_STATUSES = ("queued", "processing")


def show_client_error(exc):
    level, text = ui_messages.client_error_text(exc)
    (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)


def kb_overview_rows(kbs):
    return [{
        "Knowledge base": kb["name"] + (" (switched off)" if kb.get("enabled") is False else ""),
        "Description": kb["description"],
        "Ready": kb["counts"].get("success", 0),
        "Queued": kb["counts"].get("queued", 0),
        "Processing": kb["counts"].get("processing", 0),
        "Failed": kb["counts"].get("failed", 0),
        "Total": kb["total"],
    } for kb in kbs]


def upload_rows(response):
    """One row per file of a POST /documents response, with a plain-language reason for rejections."""
    rows = []
    for entry in response["files"]:
        error = entry.get("error") or {}
        rows.append({
            "File": (entry.get("metadata") or {}).get("original_filename") or "",
            "Result": "Accepted" if entry["status"] == "accepted" else "Rejected",
            "Reason": ui_messages.describe_error(error.get("code"), error.get("message")) if error else "",
        })
    return rows


def last_updated(document):
    """'3 days ago' (+ ' (stale)') since ingestion (F13); before that, the local time of its last status change."""
    if document.get("age_days") is not None:
        return ui_format.days_ago(document["age_days"], document.get("stale"))
    return ui_format.local_time(document.get("updated_at"))


def document_rows(documents):
    """File, status, last updated and source; a Problem column only when a document failed."""
    any_failed = any(document["ingestion_status"] == "failed" for document in documents)
    rows = []
    for document in documents:
        row = {
            "File": document["original_filename"],
            "Status": ui_messages.status_label(document["ingestion_status"]),
            "Last updated": last_updated(document),
            "Source": document.get("source_url"),
        }
        if any_failed:
            row["Problem"] = (ui_messages.describe_failure(document.get("failure_code"),
                                                           document.get("failure_reason"))
                              if document["ingestion_status"] == "failed" else "")
        rows.append(row)
    return rows


STRATEGY_LABELS = {"baseline": "Baseline (fixed-size)", "table_aware": "Table-aware"}
DIFFERS = "Differs"
STRATEGY_COLUMNS = ["File", "Applied strategy", "Recommended strategy", "Advice", "Reason", "Pages", "Tables",
                    "Table text %", "Chunks", "Table chunks"]


def strategy_label(value):
    return STRATEGY_LABELS.get(value, value or "")


def strategy_rows(documents):
    """One row per processed document: applied vs recommended strategy (F8, F9) and the measures behind it."""
    rows = []
    for document in documents:
        if not document.get("chunking_strategy"):
            continue  # queued, processing, or failed before its text was saved
        structure = document.get("structure") or {}
        share = structure.get("table_char_share")
        recommended = document.get("recommended_strategy")
        rows.append({
            "File": document["original_filename"],
            "Applied strategy": strategy_label(document["chunking_strategy"]),
            "Recommended strategy": strategy_label(recommended) or "Not available",
            "Advice": [DIFFERS] if recommended and recommended != document["chunking_strategy"] else [],
            "Reason": document.get("recommendation_reason") or "",
            "Pages": structure.get("page_count"),
            "Tables": structure.get("table_count"),
            "Table text %": round(share * 100, 1) if share is not None else None,
            "Chunks": document.get("chunk_count"),
            "Table chunks": document.get("table_chunk_count"),
        })
    return rows


def upload_files(client, kb, files):
    """Send the files to the API and keep the outcome in session state, so it survives reruns."""
    try:
        response = client.upload(kb["kb_id"], [(f.name, f.getvalue(), f.type) for f in files])
    except ApiClientError as exc:
        st.session_state[UPLOAD_RESULT_KEY] = {"kb_name": kb["name"], "error": ui_messages.client_error_text(exc)}
        return
    st.session_state[UPLOAD_RESULT_KEY] = {"kb_name": kb["name"], "rows": upload_rows(response)}
    if any(entry["status"] == "accepted" for entry in response["files"]):
        st.session_state[POLLING_KEY] = True


def show_upload_result():
    result = st.session_state.get(UPLOAD_RESULT_KEY)
    if result is None:
        return
    st.markdown("**Last upload to {0}**".format(result["kb_name"]))
    if "error" in result:
        level, text = result["error"]
        (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)
    else:
        st.dataframe(result["rows"], hide_index=True, width="stretch")


def delete_label(document):
    return "{0} ({1}, uploaded {2})".format(
        document["original_filename"], ui_messages.status_label(document["ingestion_status"]),
        ui_format.local_time(document.get("upload_timestamp")) or "unknown")


def delete_document(client, kb_id, document):
    """Button callback: call the API, keep the outcome for show_delete_result, and reset the confirmation."""
    name = document["original_filename"]
    try:
        client.delete_document(kb_id, document["document_id"])
        result = ("success", "Deleted {0}.".format(name))
    except ApiClientError as exc:
        if exc.code == "not_found":
            result = ("info", "{0} no longer exists. It may already have been deleted.".format(name))
        else:
            level, text = ui_messages.client_error_text(exc)
            result = (level, "Couldn't delete {0}. {1}".format(name, text))
    st.session_state[DELETE_RESULT_KEY] = result
    st.session_state["docs_delete_confirm_" + kb_id] = False
    st.session_state.pop("docs_delete_id_" + kb_id, None)


def show_delete_result():
    result = st.session_state.pop(DELETE_RESULT_KEY, None)
    if result is None:
        return
    level, text = result
    {"success": st.success, "info": st.info, ui_messages.LEVEL_WARNING: st.warning}.get(level, st.error)(text)


def delete_section(client, kb):
    """Pick a document, tick the confirmation, press Delete. Documents still queued or processing can't be deleted."""
    show_delete_result()
    try:
        documents = client.list_documents(kb["kb_id"])
    except ApiClientError as exc:
        show_client_error(exc)
        return
    if not documents:
        st.caption("Nothing to delete in {0}.".format(kb["name"]))
        return
    by_id = {document["document_id"]: document for document in documents}
    chosen_id = st.selectbox("Document to delete", options=list(by_id), key="docs_delete_id_" + kb["kb_id"],
                             format_func=lambda value: delete_label(by_id[value]))
    chosen = by_id[chosen_id]
    busy = chosen["ingestion_status"] in BUSY_STATUSES
    if busy:
        st.caption("This document is still {0}. Wait until it has finished, then delete it.".format(
            chosen["ingestion_status"]))
    confirmed = st.checkbox("Yes, permanently delete this document and its search entries. This can't be undone.",
                            key="docs_delete_confirm_" + kb["kb_id"], disabled=busy)
    st.button("Delete document", disabled=busy or not confirmed, on_click=delete_document,
              args=(client, kb["kb_id"], chosen))


client = ui_api_client.get_client()
st.title("Documents")
st.caption("Add, check and remove documents. Ingestion runs on this laptop: no LLM, no cost.")

try:
    kbs = client.list_kbs()
except ApiClientError as exc:
    show_client_error(exc)
    st.stop()

st.subheader("Knowledge bases")
st.dataframe(kb_overview_rows(kbs), hide_index=True, width="stretch", alt="Knowledge bases and document counts",
             column_config={"Description": st.column_config.TextColumn(width="large")})

kb_by_id = {kb["kb_id"]: kb for kb in kbs}
kb_id = st.selectbox("Knowledge base", options=list(kb_by_id), format_func=lambda value: kb_by_id[value]["name"],
                     key="docs_kb_id")
selected_kb = kb_by_id[kb_id]

with st.expander("Manage documents", icon=":material/folder_managed:"):
    upload_tab, delete_tab = st.tabs(["Upload", "Delete"])
    with upload_tab:
        with st.form("upload_form", clear_on_submit=True):
            chosen_files = st.file_uploader("Files to add to {0} (PDF, TXT or MD)".format(selected_kb["name"]),
                                            type=["pdf", "txt", "md"], accept_multiple_files=True)
            submitted = st.form_submit_button("Add files to {0}".format(selected_kb["name"]), type="primary")
        if submitted:
            if not chosen_files:
                st.warning("Choose at least one file first.")
            else:
                with st.spinner("Uploading {0} file(s)...".format(len(chosen_files))):
                    upload_files(client, selected_kb, chosen_files)
        show_upload_result()
    with delete_tab:
        delete_section(client, selected_kb)

st.subheader("Documents in {0}".format(selected_kb["name"]))
polling = st.session_state.get(POLLING_KEY, False)


# run_every is fixed when the fragment is defined, so turning polling on or off
# reruns the whole app to define it again with the new interval.
@st.fragment(run_every=POLL_SECONDS if polling else None)
def status_table(kb_id):
    try:
        documents = client.list_documents(kb_id)
    except ApiClientError as exc:
        show_client_error(exc)
        return
    needs_polling = any(document["should_poll"] for document in documents)
    if needs_polling != st.session_state.get(POLLING_KEY, False):
        st.session_state[POLLING_KEY] = needs_polling
        st.rerun(scope="app")
    if not documents:
        st.info("No documents in this knowledge base yet. Upload one under Manage documents.")
    else:
        st.dataframe(document_rows(documents), hide_index=True, width="stretch", placeholder="—",
                     alt="Documents with status, last update and source",
                     column_config={
                         "File": st.column_config.TextColumn(width="large"),
                         "Source": st.column_config.LinkColumn(
                             "Source", display_text="Open",
                             help="Public source URL from data/corpus/MANIFEST.md (empty when not listed)"),
                         "Problem": st.column_config.TextColumn(width="large"),
                     })
        if any(document.get("stale") for document in documents):
            st.caption("Stale: ingested longer ago than FRESHNESS_STALE_DAYS. Check the source for a newer version.")
    note = " Refreshing every {0} s while files are queued or processing.".format(POLL_SECONDS) if needs_polling else ""
    st.caption("Last refreshed {0}.{1}".format(datetime.now().strftime("%H:%M:%S"), note))

    strategies = strategy_rows(documents)
    if strategies:
        st.markdown("**Chunking strategy**")
        st.caption("Applied: how the document was chunked. Recommended: what the structure analysis suggests "
                   "(tables, share of text in tables, headings, line length).")
        st.dataframe(strategies, hide_index=True, width="stretch", column_order=STRATEGY_COLUMNS, placeholder="—",
                     alt="Applied and recommended chunking strategy per document",
                     column_config={
                         "File": st.column_config.TextColumn(width="medium", pinned=True),
                         "Applied strategy": st.column_config.TextColumn("Applied", width=150),
                         "Recommended strategy": st.column_config.TextColumn("Recommended", width=150),
                         "Advice": st.column_config.MultiselectColumn(
                             "Advice", options=[DIFFERS], color="orange", width=90, disabled=True,
                             help="The recommendation differs from the strategy applied"),
                         "Reason": st.column_config.TextColumn(width="large"),
                         "Pages": st.column_config.NumberColumn(width=70),
                         "Tables": st.column_config.NumberColumn(width=70),
                         "Table text %": st.column_config.NumberColumn(format="%.1f%%", width=100),
                         "Chunks": st.column_config.NumberColumn(width=80),
                         "Table chunks": st.column_config.NumberColumn(width=100),
                     })


status_table(kb_id)
