import streamlit as st

from navigation import make_sidebar

make_sidebar()

from src.auth import current_role, require_login  # noqa: E402

username = require_login()

from db.db import get_logged_user_details  # noqa: E402

user = get_logged_user_details()

st.title("🕵️ Dashboard")
st.subheader(f"Welcome, {user.name}!")

with st.container(border=True):
    st.markdown("#### Your profile")
    c1, c2 = st.columns(2)
    c1.write(f"**Name:** {user.name}")
    c1.write(f"**Username:** {user.username}")
    c2.write(f"**Email:** {user.email}")
    c2.write(f"**Role:** {current_role()}")

st.markdown("#### Tools")
c1, c2, c3 = st.columns(3)
with c1:
    st.page_link("pages/pdf_merge.py", label="PDF Merge", icon="📎")
    st.caption("Combine several PDFs into one.")
with c2:
    st.page_link("pages/pdf_split.py", label="PDF Extract & Rotate", icon="✂️")
    st.caption("Pick pages from a PDF and rotate them.")
with c3:
    st.page_link("pages/data_viewer.py", label="CSV/Excel Viewer", icon="📊")
    st.caption("Filter, chart and export tables.")

st.markdown("#### Tips")
st.markdown(
    "- Use the sidebar to switch between pages.\n"
    "- Change your name, email or password under **Settings**.\n"
    "- Uploaded files are processed in memory and are not stored on the server."
)
st.page_link("pages/settings.py", label="Open settings", icon="🔒")
