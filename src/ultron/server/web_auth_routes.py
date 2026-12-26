"""Web-mode login/logout/session routes for OpenUltron."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from ultron.server.web_auth import (
    clear_session_cookie,
    cookie_samesite,
    cookie_secure,
    get_request_ip,
    get_session_token,
    get_web_auth_store,
    has_valid_session,
    is_state_changing,
    make_session_cookie,
    origin_allowed,
    validate_login_api_key,
    web_mode_enabled,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])


def _generic_auth_failure(status_code: int = 401) -> JSONResponse:
    return JSONResponse({"detail": "Authentication failed"}, status_code=status_code)


def _csrf_forbidden() -> JSONResponse:
    return JSONResponse({"detail": "Forbidden"}, status_code=403)


def _require_web_mode() -> JSONResponse | None:
    if not web_mode_enabled():
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return None


def _check_origin(request: Request) -> JSONResponse | None:
    # Exact-origin CSRF validation for state-changing requests.
    if is_state_changing(request.method):
        origin = request.headers.get("origin")
        if origin is None or not origin_allowed(request):
            return _csrf_forbidden()
    else:
        origin = request.headers.get("origin")
        if origin is not None and not origin_allowed(request):
            return _csrf_forbidden()
    return None


@router.get("/login", include_in_schema=False)
async def login_page(request: Request) -> HTMLResponse:
    disabled = _require_web_mode()
    if disabled is not None:
        return HTMLResponse("Not found", status_code=404)
    if has_valid_session(request):
        return HTMLResponse(
            "<!doctype html><meta http-equiv='refresh' content='0;url=/'><a href='/'>Continue</a>",
            status_code=200,
        )
    return HTMLResponse(_LOGIN_HTML, status_code=200)


@router.post("/api/auth/login")
async def login(request: Request) -> JSONResponse:
    disabled = _require_web_mode()
    if disabled is not None:
        return disabled
    origin_err = _check_origin(request)
    if origin_err is not None:
        return origin_err

    store = get_web_auth_store()
    ip = get_request_ip(request)
    if not store.check_login_allowed(ip):
        # Generic response; no detail about rate limiting internals.
        return _generic_auth_failure(401)

    try:
        payload = await request.json()
    except Exception:
        store.record_login_failure(ip)
        return _generic_auth_failure(401)

    api_key = payload.get("api_key") if isinstance(payload, dict) else None
    if not isinstance(api_key, str) or not validate_login_api_key(api_key):
        store.record_login_failure(ip)
        return _generic_auth_failure(401)

    store.record_login_success(ip)
    token, max_age = store.create_session()
    response = JSONResponse({"ok": True}, status_code=200)
    response.set_cookie(**make_session_cookie(request, token, max_age))
    return response


@router.post("/api/auth/logout")
async def logout(request: Request) -> JSONResponse:
    disabled = _require_web_mode()
    if disabled is not None:
        return disabled
    origin_err = _check_origin(request)
    if origin_err is not None:
        return origin_err

    token = get_session_token(request)
    store = get_web_auth_store()
    if not token or not store.validate_session(token):
        return JSONResponse({"detail": "Authentication required"}, status_code=401)
    store.revoke_session(token)
    response = JSONResponse({"ok": True}, status_code=200)
    response.delete_cookie(
        key="ultron_session",
        path="/",
        secure=cookie_secure(request),
        httponly=True,
        samesite=cookie_samesite(),
    )
    # Also set explicit clearing cookie for robustness.
    response.set_cookie(**clear_session_cookie(request))
    return response


@router.get("/api/auth/session")
async def session_status(request: Request) -> JSONResponse:
    disabled = _require_web_mode()
    if disabled is not None:
        return disabled
    # No CSRF needed for read; origin check not required.
    if has_valid_session(request):
        return JSONResponse({"authenticated": True}, status_code=200)
    return JSONResponse({"authenticated": False}, status_code=401)


_LOGIN_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>OpenUltron Login</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #0b0f14; color: #e6edf3; display:flex; align-items:center; justify-content:center; min-height:100vh; margin:0; }
    .card { width: min(420px, calc(100vw - 2rem)); background:#121821; border:1px solid #223041; border-radius:12px; padding:24px; box-shadow: 0 10px 30px rgba(0,0,0,.35); }
    h1 { margin:0 0 8px; font-size:1.4rem; }
    p { margin:0 0 16px; color:#9fb0c0; font-size:.95rem; }
    label { display:block; margin-bottom:6px; font-size:.9rem; }
    input { width:100%; box-sizing:border-box; padding:10px 12px; border-radius:8px; border:1px solid #2d3f54; background:#0b1118; color:#e6edf3; }
    button { margin-top:14px; width:100%; padding:10px 12px; border-radius:8px; border:0; background:#2f81f7; color:white; font-weight:600; cursor:pointer; }
    button:disabled { opacity:.7; cursor:default; }
    .msg { margin-top:12px; min-height:1.2em; font-size:.9rem; color:#f85149; }
    .msg.ok { color:#3fb950; }
  </style>
</head>
<body>
  <main class="card">
    <h1>OpenUltron</h1>
    <p>Sign in to continue to the dashboard.</p>
    <form id="login-form">
      <label for="api_key">API key</label>
      <input id="api_key" name="api_key" type="password" autocomplete="current-password" required />
      <button id="submit" type="submit">Sign in</button>
      <div id="msg" class="msg" role="status" aria-live="polite"></div>
    </form>
  </main>
  <script>
    const form = document.getElementById('login-form');
    const msg = document.getElementById('msg');
    const btn = document.getElementById('submit');
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      msg.textContent = '';
      msg.className = 'msg';
      btn.disabled = true;
      try {
        const apiKey = document.getElementById('api_key').value;
        const res = await fetch('/api/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'same-origin',
          body: JSON.stringify({ api_key: apiKey })
        });
        if (res.ok) {
          msg.textContent = 'Signed in. Redirecting...';
          msg.className = 'msg ok';
          window.location.replace('/');
          return;
        }
        msg.textContent = 'Authentication failed.';
      } catch (_) {
        msg.textContent = 'Authentication failed.';
      } finally {
        btn.disabled = false;
      }
    });
  </script>
</body>
</html>"""
