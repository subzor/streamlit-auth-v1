import streamlit as st

from navigation import make_sidebar

make_sidebar()

from src.auth import require_role  # noqa: E402

require_role("admin")  # nothing below runs for non-admins

from frontend.forms import AdminForms  # noqa: E402

forms = AdminForms()

st.title("🔓 Admin Panel")
forms.show_flash()

st.subheader("Users")
st.dataframe(forms.users_table(), use_container_width=True, hide_index=True)

tab_create, tab_role, tab_pwd, tab_del = st.tabs(["Create user", "Change role", "Reset password", "Delete user"])
with tab_create:
    forms.create_user()
with tab_role:
    forms.change_user_role()
with tab_pwd:
    forms.change_user_password()
with tab_del:
    forms.delete_user()
