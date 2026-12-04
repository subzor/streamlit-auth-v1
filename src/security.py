"""
Security primitives (no Streamlit dependency): password hashing, app secret key and signed session tokens.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from src.consts import Paths

TOKEN_TTL_SECONDS = 7 * 24 * 3600

_ph = PasswordHasher()
_LEGACY_SHA256 = re.compile(r"^[0-9a-f]{64}$")


# ---------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    """Hash a plaintext password with argon2id."""
    return _ph.hash(password)


def is_legacy_hash(stored: str) -> bool:
    return bool(stored) and bool(_LEGACY_SHA256.match(stored))


def verify_password(stored: str, password: str) -> tuple[bool, bool]:
    """
    Returns (is_valid, needs_rehash). Supports argon2 hashes and legacy unsalted sha256 hex digests
    (which always need a rehash).
    """
    if not stored or password is None:
        return False, False
    if is_legacy_hash(stored):
        digest = hashlib.sha256(password.encode()).hexdigest()
        ok = hmac.compare_digest(digest, stored)
        return ok, ok
    try:
        _ph.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False, False
    return True, _ph.check_needs_rehash(stored)


def dummy_verify() -> None:
    """Burn comparable time when the user does not exist (reduces user enumeration by timing)."""
    try:
        _ph.verify(_DUMMY_HASH, "x")
    except Exception:
        pass


_DUMMY_HASH = _ph.hash("dummy-password")


# ---------------------------------------------------------------- secret key
_secret_lock = threading.Lock()
_secret_cache: bytes | None = None


def get_secret_key() -> bytes:
    """
    APP_SECRET_KEY env var, otherwise a key generated once and persisted (0600) in .streamlit/app_secret.key.
    """
    global _secret_cache
    env = os.getenv("APP_SECRET_KEY")
    if env:
        return env.encode()
    with _secret_lock:
        if _secret_cache:
            return _secret_cache
        path = Paths.SECRET_KEY_FILE
        if not os.path.exists(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(secrets.token_urlsafe(64))
            except FileExistsError:
                pass
        with open(path, "r") as f:
            key = f.read().strip()
        if not key:
            raise RuntimeError(f"Secret key file {path} is empty. Delete it or set APP_SECRET_KEY.")
        _secret_cache = key.encode()
        return _secret_cache


def _derive(purpose: bytes) -> bytes:
    return hmac.new(get_secret_key(), purpose, hashlib.sha256).digest()


def cookie_password() -> str:
    """Password for the EncryptedCookieManager, derived from the app secret."""
    return _derive(b"cookie-encryption").hex()


# ---------------------------------------------------------------- tokens
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def password_version(stored_hash: str) -> str:
    """Short fingerprint of the current password hash; binds tokens to it so a password change invalidates them."""
    return hashlib.sha256(stored_hash.encode()).hexdigest()[:16]


def issue_token(username: str, pwd_version: str = "", ttl: int = TOKEN_TTL_SECONDS, now: float | None = None) -> str:
    now = time.time() if now is None else now
    payload = {"u": username, "exp": int(now + ttl), "pv": pwd_version, "n": secrets.token_hex(8)}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_derive(b"session-token"), body.encode(), hashlib.sha256).digest())
    return f"v1.{body}.{sig}"


_revoked: dict[str, int] = {}
_revoked_lock = threading.Lock()


def parse_token(token: str | None, now: float | None = None) -> dict | None:
    """Returns the payload if signature and expiry are valid and the token was not revoked, else None."""
    if not token or not isinstance(token, str):
        return None
    try:
        version, body, sig = token.split(".")
        if version != "v1":
            return None
        expected = _b64(hmac.new(_derive(b"session-token"), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_unb64(body))
        now = time.time() if now is None else now
        if not isinstance(payload.get("u"), str) or int(payload["exp"]) < now:
            return None
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None
    with _revoked_lock:
        if payload.get("n") in _revoked:
            return None
    return payload


def revoke_token(token: str | None) -> None:
    """Server-side invalidation of a token (logout) until it would have expired anyway."""
    payload = parse_token(token)
    if not payload:
        return
    with _revoked_lock:
        now = time.time()
        for n in [n for n, exp in _revoked.items() if exp < now]:
            del _revoked[n]
        _revoked[payload["n"]] = int(payload["exp"])


def generate_admin_password() -> str:
    """Random password that satisfies validate_password()."""
    return secrets.token_urlsafe(12) + "aA1!"
