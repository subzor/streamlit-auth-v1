"""Page tests with streamlit.testing.v1.AppTest against a throwaway PostgreSQL (see tests/test_db.py)."""
import os
import re
import sys
import tempfile
import uuid

import psycopg2
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["APP_SECRET_KEY"] = "test-secret-key"

from streamlit.testing.v1 import AppTest  # noqa: E402

PAGES = ["dashboard", "settings", "admin_panel", "secrets", "pdf_merge", "pdf_split", "data_viewer"]
GOOD = "Str0ng!Passw0rd"


@pytest.fixture(scope="session")
def pg():
    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tempfile.mkdtemp(prefix="pgtest_pages_"), cleanup_mode="stop")
    m = re.search(r"host=([^&]+)", server.get_uri())
    yield {"host": m.group(1) if m else "localhost"}
    server.cleanup()


@pytest.fixture
def db(pg, monkeypatch):
    name = "p_" + uuid.uuid4().hex[:10]
    admin = psycopg2.connect(host=pg["host"], dbname="postgres", user="postgres")
    admin.autocommit = True
    admin.cursor().execute(f'CREATE DATABASE "{name}"')
    admin.close()
    for k, v in (("HOST", pg["host"]), ("PORT", "5432"), ("DBNAME", name), ("USERNAME", "postgres"),
                 ("PASSWORD", "x")):
        monkeypatch.setenv(f"POSTGRESQL_{k}", v)
    monkeypatch.setenv("ADMIN_PASSWORD", GOOD)
    from db.db import Database
    Database._initialized.clear()
    d = Database()
    assert d.config_check and d.connect()
    d.init_db()
    assert d.add_user_to_db("bob@example.com", "Bob", "bob", GOOD, "user")
    return d


def run(page, db, user=None):
    at = new_app(db)
    if user:
        at.session_state["LOGGED_IN"] = True
        at.session_state["LOGGED_USER"] = user
        at.session_state["ROLE"] = db.get_user_role(user)
    return at.switch_page(f"pages/{page}.py").run()


def new_app(db):
    # the entrypoint must be the real streamlit_app.py so that st.page_link / st.switch_page resolve; we then
    # jump straight to the page under test (the entrypoint itself is not executed)
    at = AppTest.from_file(os.path.join(ROOT, "streamlit_app.py"), default_timeout=30)
    at.session_state["DB"] = db
    return at


def texts(at):
    out = [e.value for e in at.error] + [e.value for e in at.success] + [e.value for e in at.warning]
    return " | ".join(out)


def sidebar_links(at):
    return {s.proto.page if hasattr(s.proto, "page") else str(s.proto) for s in at.sidebar.get("page_link")}


def link_labels(at):
    return {s.proto.label for s in at.sidebar.get("page_link")}


def submit(at, label):
    [b for b in at.button if b.label == label][0].click()
    return at.run()


def fill(at, label, value):
    [t for t in at.text_input if t.label == label][0].input(value)


@pytest.mark.parametrize("page", PAGES)
def test_anonymous_denied(page, db):
    at = run(page, db)
    assert not at.exception
    # redirected to the login page (streamlit_app.py ran); no protected content or navigation was rendered
    assert [t.value for t in at.title] == ["Welcome to Sub Corp"]
    assert not at.dataframe and not at.get("file_uploader") and not at.tabs and not at.get("page_link")
    assert not list(at.sidebar.get("page_link"))


@pytest.mark.parametrize("page", ["admin_panel", "secrets"])
def test_user_denied_admin_pages(page, db):
    at = run(page, db, "bob")
    assert not at.exception
    assert any("permission" in e.value for e in at.error)
    assert not at.dataframe and not at.text_input and not at.code
    assert not ({"Admin Panel", "Secrets"} & link_labels(at))
    assert {"Start", "Dashboard", "Settings", "PDF Merge", "PDF Extract & Rotate", "CSV/Excel Viewer"} <= link_labels(at)


def test_session_role_tampering_does_not_help(db):
    at = new_app(db)
    at.session_state["LOGGED_IN"] = True
    at.session_state["LOGGED_USER"] = "bob"
    at.session_state["ROLE"] = "admin"  # forged
    at.switch_page("pages/admin_panel.py").run()
    assert any("permission" in e.value for e in at.error) and not at.dataframe


def test_admin_sees_admin_pages_without_hashes(db):
    at = run("admin_panel", db, "admin")
    assert not at.exception
    assert {"Admin Panel", "Secrets"} <= link_labels(at)
    df = at.dataframe[0].value
    assert "password" not in [c.lower() for c in df.columns]
    assert set(df["username"]) == {"admin", "bob"}
    assert "argon2" not in df.to_csv()
    s = run("secrets", db, "admin")
    assert not s.exception
    assert not s.code                       # password masked by default
    s.checkbox[0].check().run()
    assert s.code[0].value == "x"


def test_dashboard_user(db):
    at = run("dashboard", db, "bob")
    assert not at.exception
    assert "Welcome, Bob" in at.subheader[0].value
    assert "argon2" not in str(at.markdown)


def test_settings_name_email_password(db):
    at = run("settings", db, "bob")
    assert not at.exception
    fill(at, "New name", "Robert")
    at = submit(at, "Change name")
    assert db.get_user_details("bob").name == "Robert"
    assert any("Name changed" in s.value for s in at.success)
    assert any("Robert" in m.value for m in at.markdown) or any("Robert" in t.value for t in at.text)

    fill(at, "New email", "not-an-email"); fill(at, "Current password", GOOD)
    at = submit(at, "Change email")
    assert any("valid email" in e.value for e in at.error)
    fill(at, "New email", "admin@admin.pl"); fill(at, "Current password", GOOD)
    at = submit(at, "Change email")
    assert db.get_user_details("bob").email == "bob@example.com"  # uniqueness enforced
    fill(at, "New email", "robert@example.com"); fill(at, "Current password", "wrong")
    at = submit(at, "Change email")
    assert db.get_user_details("bob").email == "bob@example.com"
    fill(at, "New email", "robert@example.com"); fill(at, "Current password", GOOD)
    at = submit(at, "Change email")
    assert db.get_user_details("bob").email == "robert@example.com"

    NEW = "An0ther!Passw0rd"
    fill(at, "Old password", "wrong"); fill(at, "New password", NEW); fill(at, "Confirm new password", NEW)
    at = submit(at, "Change password")
    assert db.verify_user("bob", GOOD)[0]
    fill(at, "Old password", GOOD); fill(at, "New password", "weak"); fill(at, "Confirm new password", "weak")
    at = submit(at, "Change password")
    assert db.verify_user("bob", GOOD)[0]
    fill(at, "Old password", GOOD); fill(at, "New password", NEW); fill(at, "Confirm new password", NEW)
    at = submit(at, "Change password")
    assert not at.exception
    assert db.verify_user("bob", NEW)[0] and not db.verify_user("bob", GOOD)[0]
    assert at.session_state["LOGGED_IN"] is True  # still logged in
    assert not any("logged in" in e.value for e in at.error)


def test_settings_delete_account(db):
    at = run("settings", db, "bob")
    fill(at, "Password to confirm deletion", GOOD)
    [c for c in at.checkbox if "understand" in c.label][0].check()
    at = submit(at, "Delete my account")
    assert db.get_user_role("bob") is None
    assert at.session_state["LOGGED_IN"] is False


def test_settings_last_admin_cannot_delete(db):
    at = run("settings", db, "admin")
    fill(at, "Password to confirm deletion", GOOD)
    [c for c in at.checkbox if "understand" in c.label][0].check()
    at = submit(at, "Delete my account")
    assert db.get_user_role("admin") == "admin"
    assert any("last administrator" in e.value for e in at.error)


def test_admin_create_reset_role_delete(db):
    at = run("admin_panel", db, "admin")
    fill(at, "Name", "Carol"); fill(at, "Email", "carol@example.com"); fill(at, "Username", "carol")
    fill(at, "Temporary password", "weak")
    at = submit(at, "Create user")
    assert db.get_user_role("carol") is None
    fill(at, "Name", "Carol"); fill(at, "Email", "carol@example.com"); fill(at, "Username", "carol")
    fill(at, "Temporary password", GOOD)
    at = submit(at, "Create user")
    assert db.get_user_role("carol") == "user" and db.must_change_password("carol")
    assert not at.exception

    # reset password of bob -> must change
    sel = [s for s in at.selectbox if s.key == "pwd_user"][0]
    sel.select("bob")
    fill(at, "New temporary password", "N3w!Passw0rdX")
    at = submit(at, "Reset password")
    assert db.must_change_password("bob") and db.verify_user("bob", "N3w!Passw0rdX")[0]

    # promote bob, then demote: allowed because 2 admins; self-demotion blocked
    [s for s in at.selectbox if s.key == "role_user"][0].select("bob")
    at.run()
    [s for s in at.selectbox if s.label == "New role"][0].select("admin")
    at = submit(at, "Change role")
    assert db.get_user_role("bob") == "admin"
    # bob demotes admin (as bob) -> fine; then bob (last admin) cannot demote himself/others
    at = run("admin_panel", db, "bob")
    assert "Welcome to Sub Corp" in [t.value for t in at.title]  # must_change_password enforced: redirected
    assert not at.tabs
    db.update_password("bob", GOOD)
    at = run("admin_panel", db, "bob")
    [s for s in at.selectbox if s.key == "role_user"][0].select("admin")
    at.run()
    [s for s in at.selectbox if s.label == "New role"][0].select("user")
    at = submit(at, "Change role")
    assert db.get_user_role("admin") == "user"
    # now bob is the only admin: cannot delete/demote himself (not even offered), and 'admin' deletion is fine
    assert db.count_admins() == 1
    db.edit_user_role("admin", "admin")
    [s for s in at.selectbox if s.key == "del_user"][0].select("carol")
    [c for c in at.checkbox if "sure" in c.label][0].check()
    at = submit(at, "Delete user")
    assert db.get_user_role("carol") is None


def test_last_admin_protected_even_via_forms(db):
    # only admin; bob is a user. Form refuses self targeting; DB guard also checks last admin.
    at = run("admin_panel", db, "admin")
    assert "admin" not in [s for s in at.selectbox if s.key == "role_user"][0].options  # self never offered
    db.edit_user_role("bob", "admin")
    at = run("admin_panel", db, "admin")
    [s for s in at.selectbox if s.key == "del_user"][0].select("bob")
    [c for c in at.checkbox if "sure" in c.label][0].check()
    at = submit(at, "Delete user")
    assert db.get_user_role("bob") is None  # 2 admins -> allowed
    assert db.count_admins() == 1


def test_forms_survive_single_user(db):
    db.delete_user("bob")
    at = run("admin_panel", db, "admin")
    assert not at.exception
    assert any("no other users" in i.value for i in at.info)
