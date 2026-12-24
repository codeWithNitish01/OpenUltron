"""Phone link: lets the owner's paired phone reach this Ultron from off the PC.

Ultron only answers requests addressed to this PC (localhost). The Android app
reaches it through Tailscale (`tailscale serve`), so its requests name another
host. Those are refused unless they carry the pairing key from
~/.openjarvis/phone.key in the X-Ultron-Phone header. The key is made on the PC
(Settings > Phone), shown once to type into the phone, and never committed.
Unpairing deletes it, which locks every phone out at once.
"""

from __future__ import annotations

import secrets

from ultron.core.paths import get_config_dir

KEY = get_config_dir() / "phone.key"
HEADER = "x-ultron-phone"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def paired() -> bool:
    return KEY.exists()


def pair() -> str:
    """Make the pairing key if missing (idempotent) and return it."""
    if not KEY.exists():
        KEY.parent.mkdir(parents=True, exist_ok=True)
        KEY.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    return KEY.read_text(encoding="utf-8").strip()


def unpair() -> None:
    KEY.unlink(missing_ok=True)


def verify(token: str | None) -> bool:
    if not token or not KEY.exists():
        return False
    return secrets.compare_digest(
        token.strip(), KEY.read_text(encoding="utf-8").strip()
    )


def host_of(header: str | None) -> str:
    """Host header without its port ("[::1]:8001" -> "[::1]")."""
    host = (header or "").lower()
    return host[: host.find("]") + 1] if host.startswith("[") else host.split(":")[0]


def is_local(headers) -> bool:  # noqa: ANN001  (any mapping with lowercase .get)
    """Addressed to this PC and not relayed. `tailscale serve` may forward with a
    local Host; its X-Forwarded-For / Tailscale-User-Login still mark it remote."""
    return (
        host_of(headers.get("host")) in LOCAL_HOSTS
        and not headers.get("x-forwarded-for")
        and not headers.get("tailscale-user-login")
    )


def _web_session_valid(headers: dict[str, str]) -> bool:
    try:
        from ultron.server.web_auth import SESSION_COOKIE_NAME, get_web_auth_store, web_mode_enabled
    except Exception:
        return False
    if not web_mode_enabled():
        return False
    cookies = _parse_cookies(headers.get("cookie", ""))
    token = cookies.get(SESSION_COOKIE_NAME)
    return bool(token and get_web_auth_store().validate_session(token))


def _valid_bearer_api_key(headers: dict[str, str]) -> bool:
    """Allow existing Bearer-authenticated API clients when web mode is on.

    This preserves backward compatibility without weakening phone-pairing rules.
    """
    try:
        from ultron.server.auth_middleware import _api_keys_match
        from ultron.server.web_auth import configured_api_key, web_mode_enabled
    except Exception:
        return False
    if not web_mode_enabled():
        return False
    expected = configured_api_key()
    if not expected:
        return False
    auth = headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    return scheme.lower() == "bearer" and _api_keys_match(token, expected)


def _web_mode_enabled() -> bool:
    try:
        from ultron.server.web_auth import web_mode_enabled
        return web_mode_enabled()
    except Exception:
        return False


def _web_login_bootstrap_path(path: str) -> bool:
    return path in ("/login", "/api/auth/login", "/api/auth/session", "/api/auth/logout")


def _parse_cookies(cookie_header: str) -> dict[str, str]:
    cookies: dict[str, str] = {}
    if not cookie_header:
        return cookies
    for part in cookie_header.split(";"):
        if "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        value = value.strip()
        if name:
            cookies[name] = value
    return cookies


def guard_middleware(app):  # noqa: ANN001, ANN201
    """ASGI guard: a request addressed to another host needs the pairing key.

    Covers every route (not only /v1/ultron), so `tailscale serve` exposes
    nothing to the tailnet without the key. CORS preflights never reach here:
    CORSMiddleware sits outside and answers them itself.

    When ULTRON_WEB_MODE is enabled, a valid web session (or the login/bootstrap
    endpoints needed to create one) is also accepted. Unauthenticated browser
    navigations are redirected to /login.
    """

    async def guarded(scope, receive, send):  # noqa: ANN001
        if scope["type"] in ("http", "websocket"):
            raw = scope["headers"]
            headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in raw}
            if not is_local(headers) and not verify(headers.get(HEADER)):
                path = scope.get("path", "")
                if _web_mode_enabled():
                    if _web_session_valid(headers) or _valid_bearer_api_key(headers):
                        await app(scope, receive, send)
                        return
                    if scope["type"] == "http" and _web_login_bootstrap_path(path):
                        await app(scope, receive, send)
                        return
                    if scope["type"] == "websocket":
                        await receive()  # the connect message
                        await send({"type": "websocket.close", "code": 1008})
                        return
                    # Browser navigation to UI: redirect to login.
                    if scope["type"] == "http":
                        method = scope.get("method", "GET").upper()
                        accept = headers.get("accept", "")
                        is_api = path.startswith("/v1/") or path.startswith("/api/") or path in ("/metrics", "/openapi.json", "/docs", "/redoc")
                        if method in ("GET", "HEAD") and not is_api and ("text/html" in accept or "*/*" in accept):
                            from starlette.responses import RedirectResponse
                            await RedirectResponse("/login", status_code=302)(scope, receive, send)
                            return
                        from starlette.responses import JSONResponse
                        await JSONResponse({"detail": "Authentication required"}, status_code=401)(
                            scope, receive, send
                        )
                        return
                if scope["type"] == "websocket":
                    await receive()  # the connect message
                    await send({"type": "websocket.close", "code": 1008})
                    return
                from starlette.responses import JSONResponse

                await JSONResponse({"detail": "Phone not paired"}, status_code=403)(
                    scope, receive, send
                )
                return
        await app(scope, receive, send)

    return guarded
