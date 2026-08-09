"""Admin authentication (spec §35).

Replaces the bare-ADMIN_TOKEN flow with a username/password login that
issues a short-lived, HMAC-signed session token (stdlib only — no new
dependencies). The legacy ADMIN_TOKEN remains accepted as a fallback so
existing scripts and the /dashboard endpoint keep working.

Token format:  atb1.<username>.<b64(expiry_ts)>.<b64(hmac_sha256(payload, secret))>
The secret is derived from the configured admin password, so issuing and
verifying only need the same env settings — no session table required.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time

from config import settings

TOKEN_PREFIX = "atb1"


# ---------------------------------------------------------------------------
# Password handling (PBKDF2-HMAC-SHA256, stdlib)
# ---------------------------------------------------------------------------
def _hash_password(password: str, salt: bytes, iterations: int = 120_000) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


def verify_password(username: str, password: str) -> bool:
    """Return True only for the configured admin username + password.

    Unknown usernames are rejected up front so the login endpoint never leaks
    which username is valid."""
    if username != settings.admin_username or not settings.admin_password:
        return False
    salt = hashlib.sha256(("afritech-agent-admin:" + username).encode("utf-8")).digest()
    got = _hash_password(password, salt)
    want = _hash_password(settings.admin_password, salt)
    return hmac.compare_digest(got, want)


# ---------------------------------------------------------------------------
# Session token issuing / verification
# ---------------------------------------------------------------------------
def _signature(parts: list[str]) -> bytes:
    secret = hashlib.sha256(("afritech-agent-session:" + settings.admin_password).encode()).digest()
    return hmac.new(secret, ".".join(parts).encode("utf-8"), hashlib.sha256).digest()


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(encoded: str) -> bytes:
    return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))


def issue_token(username: str, ttl_hours: int | None = None) -> str:
    ttl = ttl_hours if ttl_hours is not None else settings.auth_session_hours
    expiry = int(time.time()) + int(ttl * 3600)
    # parts[0] is the fixed prefix; parts[1] is the username; parts[2] is the
    # base64url-encoded expiry; parts[3] is the HMAC signature over parts[:3].
    parts = [TOKEN_PREFIX, username, _b64encode(str(expiry).encode("ascii"))]
    sig = _b64encode(_signature(parts))
    return ".".join(parts + [sig])


def verify_token(token: str) -> str | None:
    """Return the username if the token is valid and unexpired, else None."""
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != TOKEN_PREFIX:
        return None
    sig = _b64encode(_signature(parts[:3]))
    if not hmac.compare_digest(sig, parts[3]):
        return None
    try:
        expiry = int(_b64decode(parts[2]).decode("ascii"))
    except Exception:  # noqa: BLE001
        return None
    if expiry < time.time():
        return None
    return parts[1]


def new_session_token() -> str:
    """Helper for scripts/tests: issue a fresh admin session token."""
    return issue_token(settings.admin_username)


def random_hex(nbytes: int = 32) -> str:
    return secrets.token_hex(nbytes)
