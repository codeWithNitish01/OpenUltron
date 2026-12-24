"""Opt-in web deployment authentication for OpenUltron.

When ULTRON_WEB_MODE is enabled, browser access is gated behind a login page.
The admin authenticates with the existing OPENJARVIS_API_KEY. Successful login
creates a server-side session delivered as a Secure, HttpOnly, SameSite cookie.

Design notes:
- Session tokens are random and only their SHA-256 digest is stored server-side.
- Bearer API-key authentication remains supported for existing API clients.
- Local/phone/owner-lock flows remain independent.
- No credentials, session cookies, or auth headers are logged.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

from starlette.requests import Request

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "ultron_session"
SESSION_TTL_SECONDS = 24 * 60 * 60
_LOGIN_WINDOW_SECONDS = 60
_LOGIN_MAX_FAILURES = 5
_LOGIN_LOCKOUT_SECONDS = 300

_STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def web_mode_enabled() -> bool:
    return _truthy(os.environ.get("ULTRON_WEB_MODE"))


def _api_key() -> str:
    return os.environ.get("OPENJARVIS_API_KEY", "")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _keys_match(presented: str, expected: str) -> bool:
    try:
        return hmac.compare_digest(
            presented.encode("utf-8"), expected.encode("utf-8")
        )
    except Exception:
        return False


@dataclass
class _Session:
    digest: str
    expires_at: float


class WebAuthStore:
    """In-memory session store and login rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, _Session] = {}
        self._failures: dict[str, list[float]] = {}
        self._lockouts: dict[str, float] = {}

    def create_session(self) -> tuple[str, int]:
        token = secrets.token_urlsafe(32)
        digest = _hash_token(token)
        expires_at = time.time() + SESSION_TTL_SECONDS
        with self._lock:
            self._prune_locked()
            self._sessions[digest] = _Session(digest=digest, expires_at=expires_at)
        return token, SESSION_TTL_SECONDS

    def validate_session(self, token: str | None) -> bool:
        if not token:
            return False
        digest = _hash_token(token)
        now = time.time()
        with self._lock:
            session = self._sessions.get(digest)
            if session is None:
                return False
            if session.expires_at <= now:
                self._sessions.pop(digest, None)
                return False
            return True

    def revoke_session(self, token: str | None) -> bool:
        if not token:
            return False
        digest = _hash_token(token)
        with self._lock:
            return self._sessions.pop(digest, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()
            self._failures.clear()
            self._lockouts.clear()

    def _prune_locked(self) -> None:
        now = time.time()
        expired = [d for d, s in self._sessions.items() if s.expires_at <= now]
        for digest in expired:
            self._sessions.pop(digest, None)
        stale_ips = []
        for ip, timestamps in self._failures.items():
            fresh = [t for t in timestamps if now - t <= _LOGIN_WINDOW_SECONDS]
            if fresh:
                self._failures[ip] = fresh
            else:
                stale_ips.append(ip)
        for ip in stale_ips:
            self._failures.pop(ip, None)
        for ip, until in list(self._lockouts.items()):
            if until <= now:
                self._lockouts.pop(ip, None)

    def check_login_allowed(self, ip: str) -> bool:
        now = time.time()
        with self._lock:
            self._prune_locked()
            until = self._lockouts.get(ip, 0)
            if until > now:
                return False
            failures = [t for t in self._failures.get(ip, []) if now - t <= _LOGIN_WINDOW_SECONDS]
            self._failures[ip] = failures
            return len(failures) < _LOGIN_MAX_FAILURES

    def record_login_failure(self, ip: str) -> None:
        now = time.time()
        with self._lock:
            self._prune_locked()
            failures = [t for t in self._failures.get(ip, []) if now - t <= _LOGIN_WINDOW_SECONDS]
            failures.append(now)
            self._failures[ip] = failures
            if len(failures) >= _LOGIN_MAX_FAILURES:
                self._lockouts[ip] = now + _LOGIN_LOCKOUT_SECONDS

    def record_login_success(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)
            self._lockouts.pop(ip, None)


_store = WebAuthStore()


def get_web_auth_store() -> WebAuthStore:
    return _store


def get_request_ip(request: Request) -> str:
    # Trust X-Forwarded-For only as a best-effort identifier for rate limiting.
    # This is used for throttling, not authorization.
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded[:128]
    client = request.client
    if client and client.host:
        return client.host
    return "unknown"


def get_session_token(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    # Avoid pathological values.
    if len(token) > 512:
        return None
    return token


def has_valid_session(request: Request) -> bool:
    if not web_mode_enabled():
        return False
    return _store.validate_session(get_session_token(request))


def has_valid_session_token(token: str | None) -> bool:
    if not web_mode_enabled():
        return False
    return _store.validate_session(token)


def validate_login_api_key(presented: str | None) -> bool:
    expected = _api_key()
    if not presented or not expected:
        return False
    return _keys_match(presented, expected)


def configured_api_key() -> str:
    return _api_key()


def is_state_changing(method: str) -> bool:
    return method.upper() in _STATE_CHANGING_METHODS


def _normalize_origin(origin: str) -> str:
    return origin.strip().rstrip("/")


def _allowed_origins() -> set[str]:
    # Reuse ULTRON_ALLOWED_ORIGINS when provided; otherwise allow local HUD origins.
    raw = os.environ.get("ULTRON_ALLOWED_ORIGINS", "").strip()
    origins: set[str] = set()
    if raw:
        for item in raw.split(","):
            item = _normalize_origin(item)
            if item:
                origins.add(item)
    else:
        hud_port = os.environ.get("ULTRON_HUD_PORT", "")
        ports = [int(hud_port)] if hud_port.isdigit() else list(range(5173, 5183))
        for host in ("127.0.0.1", "localhost"):
            for port in ports:
                origins.add(f"http://{host}:{port}")
        origins.add("http://tauri.localhost")
    # The public deployment origin is a valid exact origin when configured.
    public_origin = os.environ.get("ULTRON_PUBLIC_ORIGIN", "").strip()
    if public_origin:
        origins.add(_normalize_origin(public_origin))
    return origins


def origin_allowed(request: Request) -> bool:
    """Exact-origin check for state-changing browser requests.

    Requests with no Origin header are allowed here; callers that need to enforce
    browser-origin presence should do so explicitly. Bearer-authenticated API
    clients are not cookie-authenticated and may omit Origin.
    """
    origin = request.headers.get("origin")
    if origin is None:
        return True
    return _normalize_origin(origin) in _allowed_origins()


def request_is_secure(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return forwarded == "https"


def cookie_secure(request: Request) -> bool:
    # Requirement: Secure cookie. Default to true. Allow an explicit opt-out for
    # local HTTP development only when ULTRON_WEB_INSECURE_COOKIE=1.
    if _truthy(os.environ.get("ULTRON_WEB_INSECURE_COOKIE")):
        return False
    return True


def cookie_samesite() -> str:
    # Strict avoids CSRF on top-level navigations; origin checks still apply.
    return "strict"


def make_session_cookie(request: Request, token: str, max_age: int) -> dict[str, Any]:
    return {
        "key": SESSION_COOKIE_NAME,
        "value": token,
        "max_age": max_age,
        "path": "/",
        "secure": cookie_secure(request),
        "httponly": True,
        "samesite": cookie_samesite(),
    }


def clear_session_cookie(request: Request) -> dict[str, Any]:
    return {
        "key": SESSION_COOKIE_NAME,
        "value": "",
        "max_age": 0,
        "expires": 0,
        "path": "/",
        "secure": cookie_secure(request),
        "httponly": True,
        "samesite": cookie_samesite(),
    }


def websocket_has_valid_session(websocket: Any) -> bool:
    if not web_mode_enabled():
        return False
    token = websocket.cookies.get(SESSION_COOKIE_NAME)
    if not token or len(token) > 512:
        return False
    return _store.validate_session(token)


def websocket_origin_allowed(websocket: Any) -> bool:
    origin = websocket.headers.get("origin")
    if origin is None:
        # Non-browser WS clients may not send Origin; allow only when not using
        # cookie session auth path. Caller handles.
        return True
    return _normalize_origin(origin) in _allowed_origins()
