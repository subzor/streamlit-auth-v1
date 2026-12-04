"""
Reusable authentication / authorisation helpers for pages.

    from src.auth import current_user, current_role, require_login, require_role

    require_login()                  # st.error + redirect/stop when not logged in
    require_role("admin")            # same, and the role must match (verified in the DB, not session_state)

The role is ALWAYS re-read from the database, so a demoted or deleted user loses access immediately.
"""
import streamlit as st

from src.enums import UserRoleType

LOGIN_PAGE = "streamlit_app.py"


def _db():
    """The Database stored by streamlit_app.py; created lazily if a page was opened first."""
    db = st.session_state.get("DB")
    if db is None:
        from db.db import Database  # local import: avoids import cycles
        db = Database()
        if not (db.config_check and db.connect()):
            return None
        db.init_db()
        st.session_state["DB"] = db
    return db


def _clear_session() -> None:
    st.session_state["LOGGED_IN"] = False
    st.session_state["LOGGED_USER"] = None
    st.session_state["ROLE"] = None
    st.session_state["MUST_CHANGE_PASSWORD"] = False


def current_user() -> str | None:
    """Username of the logged in user, or None. Verifies the user still exists in the DB."""
    if not st.session_state.get("LOGGED_IN"):
        return None
    username = st.session_state.get("LOGGED_USER")
    db = _db()
    if not username or db is None:
        return None
    role = db.get_user_role(username)
    if role is None:  # deleted
        _clear_session()
        return None
    st.session_state["ROLE"] = role  # keep the cached copy in sync for navigation etc.
    return username


def current_role() -> str | None:
    """Role of the logged in user as stored in the DB right now, or None when not logged in."""
    username = current_user()
    return st.session_state.get("ROLE") if username else None


def _deny(message: str, redirect: bool) -> None:
    st.error(message)
    if redirect:
        try:
            st.switch_page(LOGIN_PAGE)
        except Exception as e:  # st.switch_page signals via exceptions that must propagate (rerun)
            if type(e).__name__ in ("SwitchPageException", "RerunException", "StopException"):
                raise
    st.stop()


def require_login(allow_must_change_password: bool = False) -> str:
    """Stops the page (and redirects to the login page) unless a valid user is logged in. Returns the username."""
    username = current_user()
    if username is None:
        _deny("You must be logged in to view this page.", redirect=True)
    if not allow_must_change_password:
        db = _db()
        if db is not None and db.must_change_password(username):
            st.session_state["MUST_CHANGE_PASSWORD"] = True
            _deny("You must change your password first.", redirect=True)
    return username


def require_role(*roles) -> str:
    """Like require_login, and additionally the DB role must be one of `roles` (str or UserRoleType). Returns the username."""
    username = require_login()
    allowed = {r.value if isinstance(r, UserRoleType) else str(r) for r in roles}
    if current_role() not in allowed:
        _deny("You do not have permission to view this page.", redirect=False)
    return username
