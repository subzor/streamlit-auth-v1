"""Run with: pytest tests/test_db.py  (needs `pip install -r requirements-dev.txt`; starts a throwaway PostgreSQL)."""
import hashlib
import os
import re
import sys
import tempfile
import time
import uuid

import psycopg2
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["APP_SECRET_KEY"] = "test-secret-key"

from src import security  # noqa: E402


@pytest.fixture(scope="session")
def pg():
    pgserver = pytest.importorskip("pgserver")
    d = tempfile.mkdtemp(prefix="pgtest_")
    server = pgserver.get_server(d, cleanup_mode="stop")
    uri = server.get_uri()
    m = re.search(r"host=([^&]+)", uri)
    yield {"host": m.group(1) if m else "localhost", "uri": uri}
    server.cleanup()


@pytest.fixture
def db(pg, monkeypatch):
    name = "t_" + uuid.uuid4().hex[:10]
    admin = psycopg2.connect(host=pg["host"], dbname="postgres", user="postgres")
    admin.autocommit = True
    admin.cursor().execute(f'CREATE DATABASE "{name}"')
    admin.close()
    monkeypatch.setenv("POSTGRESQL_HOST", pg["host"])
    monkeypatch.setenv("POSTGRESQL_PORT", "5432")
    monkeypatch.setenv("POSTGRESQL_DBNAME", name)
    monkeypatch.setenv("POSTGRESQL_USERNAME", "postgres")
    monkeypatch.setenv("POSTGRESQL_PASSWORD", "x")
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    from db.db import Database
    Database._initialized.clear()
    d = Database()
    assert d.config_check and d.connect()
    return d


def test_bootstrap_generated_password(db, capfd):
    db.init_db()
    err = capfd.readouterr().err
    m = re.search(r"password: (\S+)", err)
    assert m, "generated password must be printed once"
    pwd = m.group(1)
    assert db.get_user_role("admin") == "admin"
    assert db.must_change_password("admin") is True
    # double-hash regression: the printed plaintext must log in
    assert db.verify_user("admin", pwd) == (True, "admin")
    assert db.verify_user("admin", "admin123@") == (False, None)
    # idempotent: second init prints nothing and creates nothing
    db.init_db(force=True)
    assert "password:" not in capfd.readouterr().err
    assert db.get_all_users() == ["admin"]
    # changing password clears the flag
    assert db.update_password("admin", "N3w-Passw0rd!")
    assert db.must_change_password("admin") is False
    assert db.verify_user("admin", "N3w-Passw0rd!")[0]


def test_bootstrap_env_password(db, monkeypatch, capfd):
    monkeypatch.setenv("ADMIN_PASSWORD", "Env-Passw0rd!")
    db.init_db()
    assert "password:" not in capfd.readouterr().err
    assert db.verify_user("admin", "Env-Passw0rd!") == (True, "admin")
    assert db.must_change_password("admin") is False


def test_bootstrap_promotes_existing_admin_user(db, capfd):
    db.create_users_table()
    assert db.add_user_to_db("a@b.pl", "A", "admin", "Whatever1!", role="user")
    db.init_db()
    assert db.get_user_role("admin") == "admin"
    assert db.must_change_password("admin") is True
    assert db.verify_user("admin", "Whatever1!") == (False, None)  # password was reset


def test_no_escalation_when_admin_exists(db):
    db.init_db()
    assert db.add_user_to_db("x@y.pl", "X", "bob", "Passw0rd!x")
    db.init_db(force=True)
    assert db.get_user_role("bob") == "user"


def test_legacy_sha256_upgrade(db):
    db.init_db()
    legacy = hashlib.sha256(b"Legacy-Pass1!").hexdigest()
    with db.connection.cursor() as c:
        c.execute("INSERT INTO users (email,name,username,password,role) VALUES ('l@l.pl','L','legacy',%s,'user')",
                  (legacy,))
    db.connection.commit()
    assert db.verify_user("legacy", "wrong") == (False, None)
    assert db.get_password_hash("legacy") == legacy  # not upgraded on failure
    assert db.verify_user("legacy", "Legacy-Pass1!") == (True, "user")
    new = db.get_password_hash("legacy")
    assert new.startswith("$argon2") and new != legacy
    assert db.verify_user("legacy", "Legacy-Pass1!") == (True, "user")


def test_sql_injection_resisted(db):
    db.init_db()
    assert db.add_user_to_db("u@u.pl", "U", "user1", "Passw0rd!1")
    payload = "' OR '1'='1"
    assert db.verify_user(payload, payload) == (False, None)
    assert db.verify_user("user1", payload) == (False, None)
    assert db.get_user_details(payload) is None
    assert db.get_user_role(payload) is None
    assert db.check_user_in_db(payload) is False
    assert db.check_email_in_db(payload) is False
    # injection payload stored literally, table intact
    assert db.add_user_to_db("o'brien@x.pl", "O'Brien'); DROP TABLE users;--", "x'; DROP TABLE users;--", "Passw0rd!1")
    assert db.get_user_details("x'; DROP TABLE users;--").name.startswith("O'Brien")
    assert db.delete_user("' OR '1'='1") is False
    assert len(db.get_all_users()) == 3


def test_user_details_shape(db):
    db.init_db()
    users = db.fetch_all_users_with_passwords()
    assert users[0].must_change_password is True
    from src.models import UserDetails
    assert UserDetails(1, "e", "n", "u", "p", "user").must_change_password is False


def test_reconnects_after_connection_loss(db):
    db.init_db()
    db.connection.close()
    assert db.get_user_role("admin") == "admin"
    db._holder.conn.close()
    assert db.connect()


def test_rollback_on_error(db):
    db.init_db()
    assert db.add_user_to_db("a@a.pl", "A", "dup", "Passw0rd!1")
    assert db.add_user_to_db("b@b.pl", "B", "dup", "Passw0rd!1") is False  # unique violation
    assert db.get_user_role("dup") == "user"  # connection still usable after error


def test_token_roundtrip_tamper_expiry():
    t = security.issue_token("alice", "pv1")
    assert security.parse_token(t)["u"] == "alice"
    v, body, sig = t.split(".")
    forged = security._b64(b'{"u":"admin","exp":99999999999,"pv":"pv1","n":"x"}')
    assert security.parse_token(f"{v}.{forged}.{sig}") is None
    assert security.parse_token(f"{v}.{body}.{sig[:-2]}AA") is None
    assert security.parse_token("alice") is None and security.parse_token(None) is None
    old = security.issue_token("alice", ttl=10, now=time.time() - 100)
    assert security.parse_token(old) is None
    security.revoke_token(t)
    assert security.parse_token(t) is None


def test_validators():
    from src.utils import check_valid_name, check_valid_email, non_empty_str_check
    assert check_valid_name("John_1") and not check_valid_name("John Smith!") and not check_valid_name("a b")
    assert check_valid_email("a.b-c@x.pl") and not check_valid_email("a@b") and not check_valid_email("a$b@x.pl")
    assert not non_empty_str_check("   ") and not non_empty_str_check("") and non_empty_str_check(" a ")
