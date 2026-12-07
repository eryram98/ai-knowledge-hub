"""Library page (Customer view): the knowledge bases a customer can ask about and their documents, read-only.

Only enabled knowledge bases are listed: a disabled one is hidden, standing in for "the knowledge bases you have
access to" (real per-user access is future work, docs/ARCHITECTURE.md). Only documents that are ready to search
are listed, with when they were last updated and their public source link when MANIFEST.md has one. No upload,
delete, status or codes: those are on the Admin view's Documents page.
"""

import streamlit as st

import ui_api_client
import ui_format
import ui_messages
from ui_api_client import ApiClientError


def show_client_error(exc):
    level, text = ui_messages.client_error_text(exc)
    (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)


def escape_markdown(text):
    """Show a file name as typed: no emphasis, links or LaTeX from its characters."""
    for char in "\\`*_[]$<>":
        text = text.replace(char, "\\" + char)
    return text


def ready_documents(documents):
    """Ready documents only, newest first, then by name."""
    ready = [document for document in documents if document["ingestion_status"] == "success"]
    return sorted(ready, key=lambda document: (document.get("age_days") is None, document.get("age_days") or 0,
                                               document["original_filename"].lower()))


def document_line(document):
    """'- **name** · :gray[Updated 3 days ago] · [Source](url)': the link only when MANIFEST.md has one."""
    parts = ["**{0}**".format(escape_markdown(document["original_filename"]))]
    updated = ui_format.days_ago(document.get("age_days"))
    if updated:
        parts.append(":gray[Updated {0}]".format(updated[0].lower() + updated[1:]))
    url = document.get("source_url")
    if url:
        parts.append("[Source]({0})".format(url.replace(")", "%29").replace(" ", "%20")))
    return "- " + " · ".join(parts)


def show_kb(kb):
    with st.container(border=True, height="stretch"):
        st.subheader(kb["name"])
        st.caption(kb["description"])
        try:
            documents = ready_documents(client.list_documents(kb["kb_id"]))
        except ApiClientError as exc:
            show_client_error(exc)
            return
        if not documents:
            st.info("No documents yet.")
            return
        st.markdown("\n".join(document_line(document) for document in documents))


client = ui_api_client.get_client()
st.title("Library")
st.caption("The knowledge bases you can ask about, and the documents in each.")

try:
    kbs = client.list_kbs()
except ApiClientError as exc:
    show_client_error(exc)
    st.stop()

available = [kb for kb in kbs if kb.get("enabled", True)]
if not available:
    st.info("No knowledge bases are available right now.")
for row_start in range(0, len(available), 2):
    for column, kb in zip(st.columns(2), available[row_start:row_start + 2]):
        with column:
            show_kb(kb)
