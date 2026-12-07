"""Streamlit UI for the AI Knowledge Hub: a Customer view (Library, Ask) and an Admin view (Ask, Documents, Operations).

The sidebar "View as" switch picks the view (ui_view.py). It is a view, not security: there is no login. The Ask
page is the same page in both views, so switching keeps the answer on screen; the Admin view adds its technical
details.

A pure HTTP client of the FastAPI backend (API_BASE_URL in .env, default http://127.0.0.1:8000). It never imports
backend modules. Run from the repo root, with the API already running:
    .venv\\Scripts\\python -m streamlit run ui\\app.py
"""

import os

import streamlit as st

import ui_view

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

st.set_page_config(page_title="AI Knowledge Hub", page_icon=":material/hub:", layout="wide")

# Seeded once, so the widget below needs no default (a default plus a Session State value makes Streamlit warn).
st.session_state.setdefault(ui_view.VIEW_KEY, ui_view.CUSTOMER)

if ui_view.is_admin():
    pages = {"Admin view": [
        st.Page("views/ask.py", title="Ask", icon=":material/question_answer:", url_path="ask", default=True),
        st.Page("views/documents.py", title="Documents", icon=":material/description:", url_path="documents"),
        st.Page("views/operations.py", title="Operations", icon=":material/monitoring:", url_path="operations"),
    ]}
else:
    pages = {"Customer view": [
        st.Page("views/library.py", title="Library", icon=":material/local_library:", url_path="library",
                default=True),
        st.Page("views/ask.py", title="Ask", icon=":material/question_answer:", url_path="ask"),
    ]}
navigation = st.navigation(pages)

st.logo(os.path.join(ASSETS_DIR, "logo.svg"), size="large", icon_image=os.path.join(ASSETS_DIR, "logo_icon.svg"))
st.sidebar.segmented_control("View as", options=list(ui_view.VIEWS), key=ui_view.VIEW_KEY, required=True,
                             help=ui_view.VIEW_HELP)
st.sidebar.caption("One shared layer for every team's questions: routed, grounded and cited.")
navigation.run()
