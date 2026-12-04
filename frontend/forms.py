import pandas as pd
import streamlit as st

from src.auth import _db, current_user
from src.enums import UserRoleType
from src.utils import check_valid_email, check_valid_name, non_empty_str_check, validate_password

PASSWORD_HELP = ("Password must be at least 8 characters long and contain an uppercase letter, "
                 "a lowercase letter, a digit and a special character.")
_FLASH = "_flash"


class Forms:
    """Base class: DB access, the DB-verified current user and flash messages that survive st.rerun()."""

    def __init__(self):
        self.db = _db()
        self.user_name = current_user()
        self.user_details = self.db.get_user_details(self.user_name) if self.user_name else None
        self.users_data = self.db.get_all_users() if self.db else []
        # every user except the logged in one (safe when the user is the only one / not in the list)
        self.users_copy = [u for u in self.users_data if u != self.user_name]

    # -- flash messages --------------------------------------------------
    @staticmethod
    def flash(kind: str, message: str) -> None:
        st.session_state[_FLASH] = (kind, message)

    @staticmethod
    def show_flash() -> None:
        # Always render the same placeholder: if the element tree above the tabs changes shape, Streamlit
        # rebuilds the tabs and the user is thrown back to the first one after every action.
        slot = st.empty()
        item = st.session_state.pop(_FLASH, None)
        if item:
            kind, message = item
            with slot:
                getattr(st, kind)(message)

    def done(self, message: str) -> None:
        """Success: remember the message and rerun so the page shows fresh data."""
        self.flash("success", message)
        st.rerun()


class SettingsForms(Forms):

    def profile_card(self):
        d = self.user_details
        with st.container(border=True):
            st.markdown("#### Your profile")
            st.write(f"**Name:** {d.name}")
            st.write(f"**Username:** {d.username}")
            st.write(f"**Email:** {d.email}")
            st.write(f"**Role:** {d.role}")

    def change_name_form(self):
        with st.form("Change name", clear_on_submit=True):
            new_name = st.text_input("New name", help="Letters, digits and underscores; must not start with a digit.")
            if st.form_submit_button("Change name"):
                new_name = new_name.strip()
                if not check_valid_name(new_name):
                    st.error("Please enter a valid name.")
                elif new_name == self.user_details.name:
                    st.warning("That is already your name.")
                elif self.db.update_name(self.user_name, new_name):
                    self.done("Name changed successfully.")
                else:
                    st.error("Error changing name.")

    def change_email_form(self):
        with st.form("Change email", clear_on_submit=True):
            new_email = st.text_input("New email")
            password = st.text_input("Current password", type="password")
            if st.form_submit_button("Change email"):
                new_email = new_email.strip()
                if not check_valid_email(new_email):
                    st.error("Please enter a valid email.")
                elif new_email.lower() == self.user_details.email.lower():
                    st.warning("That is already your email.")
                elif self.db.check_email_in_db(new_email):
                    st.error("This email is already in use.")
                elif not self.db.verify_user(self.user_name, password)[0]:
                    st.error("Wrong password.")
                elif self.db.update_email(self.user_name, new_email):
                    self.done("Email changed successfully.")
                else:
                    st.error("Error changing email.")

    def change_password_form(self):
        with st.form("Change password", clear_on_submit=True):
            old_password = st.text_input("Old password", type="password")
            new_password = st.text_input("New password", type="password", help=PASSWORD_HELP)
            confirm_password = st.text_input("Confirm new password", type="password")
            if st.form_submit_button("Change password"):
                if new_password != confirm_password:
                    st.error("Passwords do not match.")
                elif not validate_password(new_password):
                    st.error(PASSWORD_HELP)
                elif old_password == new_password:
                    st.error("New password cannot be the same as the old password.")
                elif not self.db.verify_user(self.user_name, old_password)[0]:
                    st.error("Wrong old password.")
                elif self.db.update_password(self.user_name, new_password):
                    self._reissue_cookie()
                    self.done("Password changed successfully.")
                else:
                    st.error("Error changing password.")

    def _reissue_cookie(self):
        """The remember-me cookie token is bound to the password hash, so the old one is now invalid.
        The session_state login stays valid for the current session; re-issue the cookie via the
        LoginPage helper (best effort: it needs the login page's cookie component)."""
        login_obj = st.session_state.get("LOGIN_OBJ")
        try:
            if login_obj is not None:
                login_obj._set_cookie_token(self.user_name)
        except Exception:
            pass  # worst case: the user has to log in again after the browser session ends

    def delete_account_form(self):
        st.warning("Deleting your account is permanent.")
        with st.form("Delete account", clear_on_submit=True):
            password = st.text_input("Password to confirm deletion", type="password")
            confirm = st.checkbox("I understand that my account will be deleted permanently")
            if st.form_submit_button("Delete my account"):
                if not confirm:
                    st.error("Please confirm the deletion.")
                elif not self.db.verify_user(self.user_name, password)[0]:
                    st.error("Wrong password.")
                elif self.user_details.role == "admin" and self.db.count_admins() <= 1:
                    st.error("You are the last administrator and cannot delete your account.")
                elif self.db.delete_user(self.user_name):
                    login_obj = st.session_state.get("LOGIN_OBJ")
                    try:
                        if login_obj is not None:
                            login_obj._clear_cookie()
                    except Exception:
                        pass
                    for key, val in (("LOGGED_IN", False), ("LOGGED_USER", None), ("ROLE", None),
                                     ("MUST_CHANGE_PASSWORD", False)):
                        st.session_state[key] = val
                    st.rerun()  # require_login() now redirects to the login page
                else:
                    st.error("Error deleting account.")


class AdminForms(Forms):
    """Only construct after require_role('admin')."""

    def users_table(self) -> pd.DataFrame:
        rows = [{"id": u.id, "username": u.username, "name": u.name, "email": u.email, "role": u.role,
                 "must change password": u.must_change_password}
                for u in self.db.fetch_all_users_with_passwords()]  # password hashes are dropped here
        return pd.DataFrame(rows)

    def _pick_user(self, label: str, key: str):
        if not self.users_copy:
            st.info("There are no other users.")
            return None
        return st.selectbox(label, self.users_copy, key=key)

    def create_user(self):
        with st.form("Create user", clear_on_submit=True):
            name = st.text_input("Name").strip()
            email = st.text_input("Email").strip()
            username = st.text_input("Username").strip()
            password = st.text_input("Temporary password", type="password", help=PASSWORD_HELP)
            role = st.selectbox("Role", UserRoleType.list(), index=UserRoleType.list().index("user"))
            if st.form_submit_button("Create user"):
                if not check_valid_name(name):
                    st.error("Please enter a valid name.")
                elif not check_valid_email(email):
                    st.error("Please enter a valid email.")
                elif self.db.check_email_in_db(email):
                    st.error("Email already exists.")
                elif not non_empty_str_check(username):
                    st.error("Please enter a username.")
                elif self.db.check_user_in_db(username):
                    st.error(f"Username {username!r} already exists.")
                elif not validate_password(password):
                    st.error(PASSWORD_HELP)
                elif self.db.add_user_to_db(email, name, username, password, role):
                    self.db.update_password(username, password, must_change=True)  # user picks their own at first login
                    self.done(f"User {username!r} created. They must change the password at first login.")

    def change_user_role(self):
        usr_name = self._pick_user("Username", "role_user")
        if usr_name is None:
            return
        with st.form("Change role", clear_on_submit=False):
            new_role = st.selectbox("New role", UserRoleType.list())
            if st.form_submit_button("Change role"):
                current = self.db.get_user_role(usr_name)
                if current is None:
                    st.error("User no longer exists.")
                elif usr_name == self.user_name:
                    st.error("You cannot change your own role.")
                elif current == "admin" and new_role != "admin" and self.db.count_admins() <= 1:
                    st.error("Cannot demote the last administrator.")
                elif current == new_role:
                    st.warning(f"{usr_name} already has the role {new_role}.")
                elif self.db.edit_user_role(usr_name, new_role):
                    self.done(f"Role of {usr_name} changed to {new_role}.")
                else:
                    st.error("Error changing role.")

    def change_user_password(self):
        usr_name = self._pick_user("Username", "pwd_user")
        if usr_name is None:
            return
        with st.form("Reset password", clear_on_submit=True):
            new_password = st.text_input("New temporary password", type="password", help=PASSWORD_HELP)
            if st.form_submit_button("Reset password"):
                if usr_name == self.user_name:
                    st.error("Change your own password on the Settings page.")
                elif not validate_password(new_password):
                    st.error(PASSWORD_HELP)
                elif self.db.update_password(usr_name, new_password, must_change=True):
                    self.done(f"Password of {usr_name} reset. They must change it at next login.")
                else:
                    st.error("Error resetting password.")

    def delete_user(self):
        usr_name = self._pick_user("Username", "del_user")
        if usr_name is None:
            return
        with st.form("Delete user", clear_on_submit=True):
            confirm = st.checkbox("Are you sure? This cannot be undone.")
            if st.form_submit_button("Delete user"):
                role = self.db.get_user_role(usr_name)
                if not confirm:
                    st.error("Please confirm the deletion.")
                elif usr_name == self.user_name:
                    st.error("You cannot delete yourself here.")
                elif role == "admin" and self.db.count_admins() <= 1:
                    st.error("Cannot delete the last administrator.")
                elif self.db.delete_user(usr_name):
                    self.done(f"User {usr_name} deleted.")
                else:
                    st.error("Error deleting user.")
