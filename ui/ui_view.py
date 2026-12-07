"""The sidebar "View as" switch: Customer (Library, Ask) or Admin (Ask with technical details, Documents, Operations).

It only changes what the screen shows. It is not access control: there is no login, anyone can switch, and the API
behind it is the same for both views (docs/ARCHITECTURE.md, "UI views").
"""

import streamlit as st

VIEW_KEY = "view_as"
CUSTOMER = "Customer"
ADMIN = "Admin"
VIEWS = (CUSTOMER, ADMIN)
VIEW_HELP = ("Changes what this screen shows: Customer is the library and plain answers, Admin adds technical "
             "details, documents and operations. It is a view, not security: there is no login and anyone can "
             "switch.")


def current_view():
    """The chosen view, Customer until someone switches."""
    view = st.session_state.get(VIEW_KEY)
    return view if view in VIEWS else CUSTOMER


def is_admin():
    return current_view() == ADMIN
