"""Library page (Customer view): the knowledge bases a customer can ask about, read-only.

Only enabled knowledge bases are listed: a disabled one is hidden, standing in for "the knowledge bases you have
access to" (real per-user access is future work, docs/ARCHITECTURE.md).
"""

import streamlit as st

import ui_api_client
import ui_messages
from ui_api_client import ApiClientError

client = ui_api_client.get_client()
st.title("Library")

try:
    kbs = client.list_kbs()
except ApiClientError as exc:
    level, text = ui_messages.client_error_text(exc)
    (st.warning if level == ui_messages.LEVEL_WARNING else st.error)(text)
    st.stop()

available = [kb for kb in kbs if kb.get("enabled", True)]
if not available:
    st.info("No knowledge bases are available right now.")
for kb in available:
    with st.container(border=True):
        st.subheader(kb["name"])
        st.caption(kb["description"])
