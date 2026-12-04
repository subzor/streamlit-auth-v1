import streamlit as st

from navigation import make_sidebar

make_sidebar()

from src.auth import require_role  # noqa: E402

require_role("admin")  # nothing below runs for non-admins

from db.db import Database  # noqa: E402

st.title("🏥 Secrets")
st.write("Database connection settings currently in use (read-only).")

db = st.session_state.get("DB")
cfg = getattr(db, "config", None)
if cfg is None:
    st.warning("No database configuration is loaded.")
    st.stop()

st.text_input("Host", value=str(cfg.host), disabled=True)
st.text_input("Port", value=str(cfg.port), disabled=True)
st.text_input("Database", value=str(cfg.database), disabled=True)
st.text_input("Username", value=str(cfg.username), disabled=True)
st.text_input("Password", value="•" * 12, disabled=True)
if st.checkbox("Reveal password"):
    st.code(str(cfg.password), language=None)
st.caption("Change these values in the environment variables or in .streamlit/secrets.toml and restart the app.")
