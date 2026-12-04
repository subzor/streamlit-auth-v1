# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A multi-page Streamlit app with its own login (PostgreSQL-backed users, roles `admin`/`user`), a settings panel, an admin panel and a few tool pages (PDF merge, PDF extract/rotate, CSV/Excel viewer). UI text and code are in English; the owner communicates in Polish.

## Commands

```bash
pip install -r requirements.txt            # app deps (streamlit is pinned <1.43, see below)
pip install -r requirements-dev.txt        # pytest + pgserver (throwaway PostgreSQL for tests)
streamlit run streamlit_app.py             # run the app (needs a DB, see Configuration)
pytest tests -q                            # whole suite (starts its own Postgres via pgserver)
pytest tests/test_pages.py -k settings     # a single test / file
```

No linter is configured.

Running from WSL on `/mnt/c/...`: Streamlit's file watcher makes every page load take ~14 s. Use `--server.fileWatcherType none` there (not needed on native Windows/Linux). The checked-in `.venv/` is a Windows venv and does not work in WSL.

## Configuration (env vars win over files)

- DB: `POSTGRESQL_HOST/PORT/DBNAME/USERNAME/PASSWORD`. If all five are set they take precedence over `.streamlit/secrets.toml` (`[connections.postgresql]`). Tests rely on this to point at a throwaway DB.
- `APP_SECRET_KEY`: signs session tokens and derives the cookie encryption password. If unset, it is generated once into `.streamlit/app_secret.key` (gitignored). Changing it logs everyone out.
- `ADMIN_PASSWORD` / `ADMIN_EMAIL`: first-run bootstrap. If no admin exists, `init_db()` creates `admin`. Without `ADMIN_PASSWORD` a random password is printed **once** to stderr and `must_change_password` is set.
- `.env`, `.streamlit/secrets.toml`, `.devcontainer/secrets.toml` hold real credentials: never read, print or commit them.

## Architecture

**Auth flow spans several files** (read them together):
- `db/db.py` `Database`: all SQL (parameterized, one cached connection per DB via `st.cache_resource`, auto-reconnect, rollback on error). Owns user CRUD, admin bootstrap and the schema migration (`ALTER TABLE ... IF NOT EXISTS must_change_password`).
- `src/security.py` (no Streamlit import): argon2 hashing (legacy 64-hex sha256 hashes still verify and are upgraded on login), HMAC-signed expiring session tokens. A token embeds a fingerprint of the password hash, so changing a password invalidates old cookies. The revocation list is in memory only.
- `frontend/widgets.py` `LoginPage`: renders login/sign-up, stores the token in a cookie via `cookie_manager/` (a custom Streamlit component), restores the session from it on reload and re-reads the role from the DB.
- `src/auth.py`: `current_user()`, `current_role()`, `require_login()`, `require_role(...)`. **Authorization always re-reads the role from the DB, never trusts `st.session_state["ROLE"]`.**
- `streamlit_app.py` is the entry point and the login page; it builds `LoginPage` and puts `DB`/`LOGIN_OBJ` into `st.session_state`.

**Page convention.** Every file in `pages/` starts with `make_sidebar()` (from `navigation.py`) and then `require_login()` or `require_role("admin")` before building any UI. `admin_panel.py` and `secrets.py` are admin-only. `showSidebarNavigation = false` in `.streamlit/config.toml` hides Streamlit's default nav, so new pages must also be added to `navigation.py`.

**Cookie gotcha.** The cookie component only lives where it is rendered. Cookie writes made from non-start pages (password change, logout) go into a queue in `st.session_state["CookieManager.queue"]` and are delivered by `flush_cookie_queue()`, which `make_sidebar()` calls on every page. The flush uses its own component key (`key_prefix="flush."`) to avoid `StreamlitDuplicateElementKey`.

**Forms and flash messages.** `frontend/forms.py` (`SettingsForms`, `AdminForms`) shows results through `show_flash()`, which must always render the same `st.empty()` placeholder; changing the element count above `st.tabs` makes Streamlit reset the user to the first tab.

**Tools.** Pure logic lives in `src/tools/` (`pdf_tools.py`, `data_tools.py`, no Streamlit imports) and is unit-tested directly; `pages/pdf_merge.py`, `pdf_split.py`, `data_viewer.py` are thin UIs. The CSV loader auto-detects delimiter/encoding and skips metadata lines before the table header.

## Testing notes

- `tests/test_db.py` and `tests/test_pages.py` start a real PostgreSQL through `pgserver` (unix socket, no credentials). Page tests use `streamlit.testing.v1.AppTest` with `streamlit_app.py` as the entry point (needed for `st.switch_page`/`st.page_link`) and set `POSTGRESQL_*` via `monkeypatch`.
- `AppTest` cannot drive `file_uploader` or the cookie component, so upload flows and cookie/login persistence were verified with a headless browser (Playwright) against a throwaway DB, outside the repo.
- Streamlit is pinned `<1.43`; the old `navigation.py` used `streamlit.source_util`, which newer versions removed (the current one uses only public APIs).
