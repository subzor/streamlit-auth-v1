"""Sidebar navigation. Uses only public Streamlit APIs; access control itself lives in src.auth (require_login / require_role)."""
import streamlit as st

from frontend.widgets import flush_cookie_queue
from src.auth import current_role, current_user

FOOTER_HTML = """<div style='position: fixed; left: 0; bottom: 0; width: 336px;
                              background-color: grey; color: white; text-align: center;'>
  <p>Developed with ❤️ by [Subzor]</p>
</div>"""


def make_sidebar() -> None:
    """Renders the sidebar for a logged in user. Anonymous users get an empty sidebar
    (protected pages call require_login(), which redirects them to the login page)."""
    flush_cookie_queue()
    with st.sidebar:
        username = current_user()  # verified against the DB
        if username is None:
            return
        st.write(f"Logged in as: {username}")
        st.write("")
        st.title("💎 Sub Corp")
        st.page_link("streamlit_app.py", label="Start", icon="🏠")
        st.page_link("pages/dashboard.py", label="Dashboard", icon="🕵️")
        st.page_link("pages/settings.py", label="Settings", icon="🔒")

        st.caption("Tools")
        st.page_link("pages/pdf_merge.py", label="PDF Merge", icon="📎")
        st.page_link("pages/pdf_split.py", label="PDF Extract & Rotate", icon="✂️")
        st.page_link("pages/data_viewer.py", label="CSV/Excel Viewer", icon="📊")

        if current_role() == "admin":
            st.caption("Administration")
            st.page_link("pages/admin_panel.py", label="Admin Panel", icon="🔓")
            st.page_link("pages/secrets.py", label="Secrets", icon="🏥")

        st.write("")
        login_obj = st.session_state.get("LOGIN_OBJ")
        if login_obj is not None:
            login_obj.logout_widget()
        st.markdown(FOOTER_HTML, unsafe_allow_html=True)
