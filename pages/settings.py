import streamlit as st

from navigation import make_sidebar

make_sidebar()

from src.auth import require_login  # noqa: E402

require_login()

from frontend.forms import SettingsForms  # noqa: E402

st.title("🔓 Settings")
st.write("Manage your personal data.")

forms = SettingsForms()
forms.show_flash()
forms.profile_card()

tab_name, tab_email, tab_pwd, tab_del = st.tabs(["Name", "Email", "Password", "Delete account"])
with tab_name:
    forms.change_name_form()
with tab_email:
    forms.change_email_form()
with tab_pwd:
    forms.change_password_form()
with tab_del:
    forms.delete_account_form()
