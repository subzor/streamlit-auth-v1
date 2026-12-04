import logging
import os
import sys
import threading
from types import SimpleNamespace

import psycopg2
import psycopg2.errors
import streamlit as st

from frontend.widgets import SecretsPage
from src.consts import Paths
from src.models import UserDetails
from src.security import (
    dummy_verify,
    generate_admin_password,
    hash_password as _argon_hash,
    is_legacy_hash,
    verify_password,
)
from src.utils import non_empty_str_check

logger = logging.getLogger(__name__)

USER_COLUMNS = "id, email, name, username, password, role, must_change_password"
_ADVISORY_LOCK_KEY = 7283940112  # serialises first-run bootstrap across sessions/processes


class _ConnectionHolder:
    """Process-wide holder of the single shared connection (all access is serialised by `lock`)."""

    def __init__(self):
        self.conn = None
        self.lock = threading.RLock()


@st.cache_resource(show_spinner=False)
def _get_holder(dsn_key: str) -> _ConnectionHolder:
    return _ConnectionHolder()


def _env_config() -> dict | None:
    cfg = {
        "host": os.getenv("POSTGRESQL_HOST"),
        "port": os.getenv("POSTGRESQL_PORT"),
        "database": os.getenv("POSTGRESQL_DBNAME"),
        "username": os.getenv("POSTGRESQL_USERNAME"),
        "password": os.getenv("POSTGRESQL_PASSWORD"),
    }
    return cfg if all(cfg.values()) else None


class Database:
    # dsn keys already initialised in this process (init_db is cheap after the first call)
    _initialized: set = set()

    def __init__(self):
        self.secrets_page = SecretsPage()
        self.config = self._get_config()
        self.config_check = False
        self._conn_kwargs: dict = {}
        self._holder: _ConnectionHolder | None = None
        if self.config:
            self.config_check = self._check_config()
            if self.config_check:
                self._conn_kwargs = dict(host=str(self.config.host), port=str(self.config.port),
                                         dbname=str(self.config.database), user=str(self.config.username),
                                         password=str(self.config.password), connect_timeout=10)
                key = f"{self.config.host}:{self.config.port}/{self.config.database}/{self.config.username}"
                self._dsn_key = key
                self._holder = _get_holder(key)

    # ------------------------------------------------------------------ config
    @staticmethod
    def _get_config():
        """Env vars (POSTGRESQL_*) win over .streamlit/secrets.toml. Never raises when secrets are missing."""
        env = _env_config()
        if env:
            return SimpleNamespace(**env)
        if not os.path.exists(Paths.SECRETS_FILE):
            return None
        try:
            raw = st.secrets["connections"]["postgresql"]
            return SimpleNamespace(**{k: raw.get(k) for k in ("host", "port", "database", "username", "password")})
        except Exception:
            st.error("The secrets file structure is incorrect. Read the README.md file for more information.")
            if st.button("Clear secrets file? This will delete all secrets"):
                os.remove(Paths.SECRETS_FILE)
                st.rerun()
            return None

    def _check_config(self) -> bool:
        c = self.config
        if not all([c.host, c.port, c.database, c.username, c.password]):
            st.error("Missing database secrets. Read the README.md file for more information.")
            self.secrets_page.secrets_widget()
            return False
        return True

    # -------------------------------------------------------------- connection
    def _open(self):
        conn = psycopg2.connect(**self._conn_kwargs)
        return conn

    def _ensure_connection(self):
        h = self._holder
        if h.conn is None or h.conn.closed:
            h.conn = self._open()
        return h.conn

    def _drop_connection(self):
        h = self._holder
        try:
            if h.conn is not None:
                h.conn.close()
        except Exception:
            pass
        h.conn = None

    @property
    def connection(self):
        """The shared, healthy connection (reconnects if needed)."""
        with self._holder.lock:
            return self._ensure_connection()

    def connect(self) -> bool:
        if not self.config_check:
            return False
        try:
            with self._holder.lock:
                conn = self._ensure_connection()
                try:
                    with conn.cursor() as cur:
                        cur.execute("SELECT 1")
                    conn.rollback()
                except psycopg2.Error:
                    self._drop_connection()
                    self._ensure_connection()
            return True
        except psycopg2.Error:
            st.error("Connection error. Please check your secrets.")
            self.secrets_page.secrets_widget()
            return False

    def _tx(self, fn):
        """Run fn(cursor) in one transaction: commit on success, rollback on error, reconnect once if the link died."""
        with self._holder.lock:
            for attempt in (0, 1):
                conn = None
                try:
                    conn = self._ensure_connection()
                    with conn.cursor() as cur:
                        result = fn(cur)
                    conn.commit()
                    return result
                except (psycopg2.OperationalError, psycopg2.InterfaceError):
                    self._drop_connection()
                    if attempt == 1:
                        raise
                except Exception:
                    try:
                        if conn is not None and not conn.closed:
                            conn.rollback()
                    except Exception:
                        self._drop_connection()
                    raise

    def _fetchone(self, sql, params=()):
        def run(cur):
            cur.execute(sql, params)
            return cur.fetchone()
        return self._tx(run)

    def _fetchall(self, sql, params=()):
        def run(cur):
            cur.execute(sql, params)
            return cur.fetchall()
        return self._tx(run)

    def _exec(self, sql, params=()) -> int:
        def run(cur):
            cur.execute(sql, params)
            return cur.rowcount
        return self._tx(run)

    # ----------------------------------------------------------------- hashing
    @staticmethod
    def hash_password(password) -> str:
        """argon2id hash of a plaintext password."""
        return _argon_hash(password)

    # ------------------------------------------------------------------ schema
    def table_exists(self, table_name) -> bool:
        try:
            row = self._fetchone(
                "SELECT EXISTS (SELECT FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_name = %s)", (table_name,))
            return bool(row[0])
        except psycopg2.Error as e:
            st.error(f"table_exists: {e}")
            return False

    def create_users_table(self) -> None:
        try:
            self._exec('''CREATE TABLE IF NOT EXISTS users
                          (id SERIAL PRIMARY KEY,
                           email TEXT NOT NULL UNIQUE,
                           name TEXT NOT NULL,
                           username TEXT NOT NULL UNIQUE,
                           password TEXT NOT NULL,
                           role TEXT NOT NULL,
                           must_change_password BOOLEAN NOT NULL DEFAULT FALSE)''')
        except psycopg2.Error as e:
            st.error(f"create_users_table: {e}")

    def _migrate(self) -> None:
        try:
            self._exec("ALTER TABLE users ADD COLUMN IF NOT EXISTS "
                       "must_change_password BOOLEAN NOT NULL DEFAULT FALSE")
        except psycopg2.Error as e:
            st.error(f"migrate: {e}")

    def ensure_admin_exists(self) -> None:
        """
        If no user with role 'admin' exists, create (or promote) the user 'admin'.
        Password: env ADMIN_PASSWORD, else random (printed once to the server console, must_change_password set).
        """
        try:
            def run(cur):
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (_ADVISORY_LOCK_KEY,))
                cur.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1")
                if cur.fetchone():
                    return None
                env_pwd = os.getenv("ADMIN_PASSWORD")
                password = env_pwd or generate_admin_password()
                must_change = not env_pwd
                hashed = _argon_hash(password)
                cur.execute("SELECT 1 FROM users WHERE username = 'admin'")
                if cur.fetchone():
                    # an 'admin' account exists without the admin role and no admin exists at all: promote it
                    # and reset its password, since its current credentials are of unknown strength.
                    cur.execute("UPDATE users SET role = 'admin', password = %s, must_change_password = %s "
                                "WHERE username = 'admin'", (hashed, must_change))
                else:
                    email = os.getenv("ADMIN_EMAIL") or "admin@admin.pl"
                    cur.execute("SELECT 1 FROM users WHERE email = %s", (email,))
                    if cur.fetchone():
                        email = f"admin+{os.urandom(4).hex()}@admin.pl"
                    cur.execute("INSERT INTO users (email, name, username, password, role, must_change_password) "
                                "VALUES (%s, 'Admin', 'admin', %s, 'admin', %s)", (email, hashed, must_change))
                return None if env_pwd else password

            generated = self._tx(run)
            if generated:
                banner = ("\n" + "=" * 64 +
                          "\n  FIRST RUN: admin account created."
                          f"\n  username: admin\n  password: {generated}"
                          "\n  You will be required to change it at first login. Shown ONLY ONCE."
                          "\n" + "=" * 64 + "\n")
                print(banner, file=sys.stderr, flush=True)
                logger.warning("Bootstrap admin account created with a generated password (see console banner).")
        except psycopg2.Error as e:
            st.error(f"ensure_admin_exists: {e}")

    def init_db(self, force: bool = False) -> None:
        if not self.config_check:
            return
        key = self._dsn_key
        if key in Database._initialized and not force:
            return
        if not self.table_exists('users'):
            self.create_users_table()
        self._migrate()
        self.ensure_admin_exists()
        Database._initialized.add(key)

    # ------------------------------------------------------------------- users
    def add_user_to_db(self, email, name, username, password, role='user') -> bool:
        """`password` is PLAINTEXT; it is hashed exactly once here."""
        try:
            self._exec("INSERT INTO users (email, name, username, password, role) VALUES (%s, %s, %s, %s, %s)",
                       (email, name, username, _argon_hash(password), role))
            return True
        except psycopg2.errors.UniqueViolation:
            st.error("Add user: username or email already exists.")
            return False
        except psycopg2.Error as e:
            st.error(f"Add user: {e}")
            return False

    def check_email_in_db(self, email) -> bool:
        try:
            return bool(self._fetchone("SELECT 1 FROM users WHERE email = %s", (email,)))
        except psycopg2.Error as e:
            st.error(f"unique_email_in_db {e}")
        return True

    def check_user_in_db(self, username) -> bool | None:
        if not non_empty_str_check(username):
            return None
        try:
            return bool(self._fetchone("SELECT 1 FROM users WHERE username = %s", (username,)))
        except psycopg2.Error as e:
            st.error(f"check_user_in_db {e}")
        return True

    def get_user_role(self, username) -> str | None:
        try:
            row = self._fetchone("SELECT role FROM users WHERE username = %s", (username,))
            return row[0] if row else None
        except psycopg2.Error as e:
            st.error(f"get_user_role {e}")
            return None

    def must_change_password(self, username) -> bool:
        try:
            row = self._fetchone("SELECT must_change_password FROM users WHERE username = %s", (username,))
            return bool(row and row[0])
        except psycopg2.Error as e:
            st.error(f"must_change_password {e}")
            return False

    def get_password_hash(self, username) -> str | None:
        try:
            row = self._fetchone("SELECT password FROM users WHERE username = %s", (username,))
            return row[0] if row else None
        except psycopg2.Error as e:
            st.error(f"get_password_hash {e}")
            return None

    def verify_user(self, username: str, password: str) -> tuple[bool, str | None]:
        """Checks credentials; legacy sha256 hashes are transparently upgraded to argon2 on success."""
        try:
            row = self._fetchone("SELECT password, role FROM users WHERE username = %s", (username,))
            if not row:
                dummy_verify()
                return False, None
            stored, role = row
            ok, needs_rehash = verify_password(stored, password)
            if not ok:
                return False, None
            if needs_rehash or is_legacy_hash(stored):
                try:
                    # only if the hash did not change meanwhile
                    self._exec("UPDATE users SET password = %s WHERE username = %s AND password = %s",
                               (_argon_hash(password), username, stored))
                except psycopg2.Error:
                    pass  # upgrade is best effort; login still succeeds
            return True, role
        except psycopg2.Error as e:
            st.error(f"verify_user {e}")
            return False, None

    @staticmethod
    def _row_to_user(row) -> UserDetails:
        return UserDetails(*row)

    def fetch_all_users_with_passwords(self) -> list:
        try:
            rows = self._fetchall(f"SELECT {USER_COLUMNS} FROM users ORDER BY id")
            return [self._row_to_user(r) for r in rows]
        except psycopg2.Error as e:
            st.error(f"fetch_all_users_with_passwords {e}")
            return []

    def edit_user_role(self, username, role) -> bool:
        try:
            return self._exec("UPDATE users SET role = %s WHERE username = %s", (role, username)) > 0
        except psycopg2.Error as e:
            st.error(f"edit_user_role {e}")
            return False

    def delete_user(self, username) -> bool:
        try:
            return self._exec("DELETE FROM users WHERE username = %s", (username,)) > 0
        except psycopg2.Error as e:
            st.error(f"delete_user {e}")
            return False

    def update_password(self, username, password, must_change: bool = False) -> bool:
        """`password` is PLAINTEXT. Clears must_change_password (unless must_change=True, e.g. admin reset)."""
        try:
            return self._exec("UPDATE users SET password = %s, must_change_password = %s WHERE username = %s",
                              (_argon_hash(password), must_change, username)) > 0
        except psycopg2.Error as e:
            st.error(f"update_password {e}")
            return False

    def update_email(self, username, email) -> bool:
        try:
            return self._exec("UPDATE users SET email = %s WHERE username = %s", (email, username)) > 0
        except psycopg2.Error as e:
            st.error(f"update_email {e}")
            return False

    def update_name(self, username, name) -> bool:
        try:
            return self._exec("UPDATE users SET name = %s WHERE username = %s", (name, username)) > 0
        except psycopg2.Error as e:
            st.error(f"update_name {e}")
            return False

    def get_user_details(self, username) -> UserDetails | None:
        try:
            row = self._fetchone(f"SELECT {USER_COLUMNS} FROM users WHERE username = %s", (username,))
            return self._row_to_user(row) if row else None
        except psycopg2.Error as e:
            st.error(f"get_user_details {e}")
            return None

    def count_admins(self) -> int:
        """Number of users with role 'admin' (used to protect the last remaining admin)."""
        try:
            return int(self._fetchone("SELECT COUNT(*) FROM users WHERE role = 'admin'")[0])
        except psycopg2.Error as e:
            st.error(f"count_admins {e}")
            return 0

    def get_all_users(self) -> list:
        try:
            return [r[0] for r in self._fetchall("SELECT username FROM users ORDER BY id")]
        except psycopg2.Error as e:
            st.error(f"get_all_users {e}")
            return []


def get_logged_user_details():
    """
    Returns the logged in user's details.
    """
    db = st.session_state.get("DB")
    try:
        return db.get_user_details(st.session_state.get("LOGGED_USER"))
    except AttributeError:
        pass
