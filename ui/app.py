"""Streamlit UI for the AI Knowledge Hub (F5): Documents, Ask and Operations (F12) pages.

A pure HTTP client of the FastAPI backend (API_BASE_URL in .env, default
http://127.0.0.1:8000). It never imports backend modules. Run from the repo root,
with the API already running:
    .venv\\Scripts\\python -m streamlit run ui\\app.py
"""

import os

import streamlit as st

import ui_config

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

st.set_page_config(page_title="AI Knowledge Hub", page_icon=":material/hub:", layout="wide")

navigation = st.navigation([
    st.Page("views/documents.py", title="Documents", icon=":material/description:", default=True),
    st.Page("views/ask.py", title="Ask", icon=":material/question_answer:", url_path="ask"),
    st.Page("views/operations.py", title="Operations", icon=":material/monitoring:", url_path="operations"),
])
st.logo(os.path.join(ASSETS_DIR, "logo.svg"), size="large", icon_image=os.path.join(ASSETS_DIR, "logo_icon.svg"))
st.sidebar.caption("One shared layer for every team's questions: routed, grounded and cited.")
st.sidebar.caption("API: {0}".format(ui_config.load_config().api_base_url))
navigation.run()
