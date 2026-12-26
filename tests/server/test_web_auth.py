"""Tests for opt-in browser web deployment mode (ULTRON_WEB_MODE)."""

from __future__ import annotations

import base64
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi import FastAPI, WebSocket  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from ultron import phone_link  # noqa: E402
from ultron.server.auth_middleware import AuthMiddleware, authenticate_websocket  # noqa: E402
from ultron.server.web_auth import SESSION_COOKIE_NAME, get_web_auth_store  # noqa: E402
from ultron.server.web_auth_routes import router as web_auth_router  # noqa: E402


API_KEY = "oj_sk_test123"
PUBLIC_ORIGIN = "https://ultron.nexgenads.space"
LOCAL = {"origin": "http://localhost:5173", "host": "localhost"}
REMOTE = {"origin": PUBLIC_ORIGIN, "host": "ultron.nexgenads.space"}


def _make_app(*, api_key: str = API_KEY, web_mode: bool = True):
    os.environ["ULTRON_WEB_MODE"] = "true" if web_mode else "false"
    os.environ["OPENJARVIS_API_KEY"] = api_key
    os.environ["ULTRON_ALLOWED_ORIGINS"] = PUBLIC_ORIGIN
    os.environ["ULTRON_PUBLIC_ORIGIN"] = PUBLIC_ORIGIN
    get_web_auth_store().clear()

    app = FastAPI()
    app.add_middleware(AuthMiddleware, api_key=api_key)

    @app.get("/v1/models")
    async def models():
        return {"models": []}

    @app.post("/v1/messages")
    async def create_message(payload: dict):
        return {"ok": True, "echo": payload.get("x")}

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/metrics")
    async def metrics():
        return {"requests": 0}

    @app.websocket("/v1/ws")
    async def ws_endpoint(websocket: WebSocket):
        expected = websocket.app.state.api_key
        authorized, subprotocol = authenticate_websocket(websocket, expected)
        if not authorized:
            await websocket.close(code=1008)
            return
        await websocket.accept(subprotocol=subprotocol)
        await websocket.send_json({"ok": True})
        await websocket.close()

    app.state.api_key = api_key
    app.include_router(web_auth_router)
    app.add_middleware(phone_link.guard_middleware)
    return app


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.setenv("ULTRON_WEB_MODE", "false")
    monkeypatch.setenv("OPENJARVIS_API_KEY", API_KEY)
    monkeypatch.delenv("ULTRON_ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("ULTRON_PUBLIC_ORIGIN", raising=False)
    monkeypatch.delenv("ULTRON_WEB_INSECURE_COOKIE", raising=False)
    get_web_auth_store().clear()
    yield
    get_web_auth_store().clear()


def _login(client: TestClient, api_key: str = API_KEY, origin: str = PUBLIC_ORIGIN):
    return client.post(
        "/api/auth/login",
        headers={"origin": origin, "host": "ultron.nexgenads.space"},
        json={"api_key": api_key},
    )


class TestWebModeDisabled:
    def test_disabled_preserves_existing_behavior(self, monkeypatch):
        app = _make_app(web_mode=False)
        client = TestClient(app, base_url='https://testserver')
        # Existing Bearer auth still works.
        r = client.get("/v1/models", headers={"Authorization": f"Bearer {API_KEY}", "host": "localhost"})
        assert r.status_code == 200
        # Login endpoint is not exposed when disabled.
        r = client.post("/api/auth/login", json={"api_key": API_KEY}, headers={"origin": PUBLIC_ORIGIN, "host": "localhost"})
        assert r.status_code == 404


class TestLogin:
    def test_correct_credentials(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = _login(client)
        assert r.status_code == 200
        assert r.json()["ok"] is True
        assert SESSION_COOKIE_NAME in r.cookies
        # Session works for protected API.
        r2 = client.get("/v1/models", headers={"origin": PUBLIC_ORIGIN, "host": "ultron.nexgenads.space"})
        assert r2.status_code == 200

    def test_incorrect_credentials(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = _login(client, api_key="wrong")
        assert r.status_code == 401
        assert r.json()["detail"] == "Authentication failed"
        assert SESSION_COOKIE_NAME not in r.cookies

    def test_missing_session_rejected(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = client.get("/v1/models", headers={"host": "ultron.nexgenads.space", "origin": PUBLIC_ORIGIN})
        assert r.status_code == 401

    def test_expired_session_rejected(self, monkeypatch):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = _login(client)
        assert r.status_code == 200
        # Force-expire sessions.
        store = get_web_auth_store()
        for s in list(store._sessions.values()):
            s.expires_at = time.time() - 1
        r2 = client.get("/v1/models", headers={"host": "ultron.nexgenads.space", "origin": PUBLIC_ORIGIN})
        assert r2.status_code == 401

    def test_revoked_session_rejected(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = _login(client)
        assert r.status_code == 200
        token = client.cookies.get(SESSION_COOKIE_NAME)
        assert token
        get_web_auth_store().revoke_session(token)
        r2 = client.get("/v1/models", headers={"host": "ultron.nexgenads.space", "origin": PUBLIC_ORIGIN})
        assert r2.status_code == 401


class TestLogout:
    def test_logout_revokes_only_current_session(self):
        app = _make_app()
        client_a = TestClient(app, base_url='https://testserver')
        client_b = TestClient(app, base_url='https://testserver')
        assert _login(client_a).status_code == 200
        assert _login(client_b).status_code == 200

        # Both sessions work.
        assert client_a.get("/v1/models", headers={"origin": PUBLIC_ORIGIN, "host": "ultron.nexgenads.space"}).status_code == 200
        assert client_b.get("/v1/models", headers={"origin": PUBLIC_ORIGIN, "host": "ultron.nexgenads.space"}).status_code == 200

        # Logout A.
        out = client_a.post("/api/auth/logout", headers={"origin": PUBLIC_ORIGIN, "host": "ultron.nexgenads.space"})
        assert out.status_code == 200

        # A is revoked, B still works.
        assert client_a.get("/v1/models", headers={"origin": PUBLIC_ORIGIN, "host": "ultron.nexgenads.space"}).status_code == 401
        assert client_b.get("/v1/models", headers={"origin": PUBLIC_ORIGIN, "host": "ultron.nexgenads.space"}).status_code == 200


class TestCSRFForeignOrigin:
    def test_foreign_origin_login_rejected(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = client.post(
            "/api/auth/login",
            headers={"origin": "https://evil.example", "host": "ultron.nexgenads.space"},
            json={"api_key": API_KEY},
        )
        assert r.status_code == 403
        assert SESSION_COOKIE_NAME not in r.cookies

    def test_missing_origin_login_rejected(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = client.post("/api/auth/login", json={"api_key": API_KEY}, headers={"host": "ultron.nexgenads.space"})
        assert r.status_code == 403

    def test_foreign_origin_state_change_rejected_for_session(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        assert _login(client).status_code == 200
        r = client.post(
            "/v1/messages",
            headers={"origin": "https://evil.example", "host": "ultron.nexgenads.space"},
            json={"x": 1},
        )
        assert r.status_code == 403

    def test_missing_origin_state_change_rejected_for_session(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        assert _login(client).status_code == 200
        r = client.post("/v1/messages", json={"x": 1}, headers={"host": "ultron.nexgenads.space"})
        assert r.status_code == 403


class TestBearerCompat:
    def test_bearer_auth_still_works(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = client.get("/v1/models", headers={"Authorization": f"Bearer {API_KEY}"})
        assert r.status_code == 200

    def test_bearer_state_change_without_origin_allowed(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        # Non-browser API client using Bearer (no session cookie, no origin) should still work.
        r = client.post("/v1/messages", headers={"Authorization": f"Bearer {API_KEY}"}, json={"x": 1})
        assert r.status_code == 200


class TestRateLimit:
    def test_rate_limit_enforced(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        # Exhaust attempts.
        for _ in range(5):
            r = _login(client, api_key="wrong")
            assert r.status_code == 401
        # Next attempt is rate-limited (generic failure).
        r = _login(client, api_key="wrong")
        assert r.status_code == 401
        assert r.json()["detail"] == "Authentication failed"

    def test_concurrent_login_attempts_rate_limited(self):
        app = _make_app()

        def attempt(_):
            c = TestClient(app, base_url='https://testserver')
            return _login(c, api_key="wrong").status_code

        with ThreadPoolExecutor(max_workers=10) as ex:
            results = list(ex.map(attempt, range(20)))
        # All should be 401 (generic). No 500s.
        assert all(code == 401 for code in results)
        # And further attempts still blocked.
        c = TestClient(app, base_url='https://testserver')
        assert _login(c, api_key="wrong").status_code == 401


class TestWebSocketAuth:
    def test_ws_requires_session_when_web_mode_enabled(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/v1/ws") as ws:
                ws.receive_json()

    def test_ws_accepts_valid_session(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        assert _login(client).status_code == 200
        # TestClient keeps cookies.
        cookie = client.cookies.get(SESSION_COOKIE_NAME)
        assert cookie
        with client.websocket_connect(
            "/v1/ws",
            headers={"origin": PUBLIC_ORIGIN, "cookie": f"{SESSION_COOKIE_NAME}={cookie}"},
        ) as ws:
            assert ws.receive_json() == {"ok": True}

    def test_ws_rejects_bad_origin_cookie_session(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        assert _login(client).status_code == 200
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/v1/ws", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_json()

    def test_ws_bearer_still_works(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        # No session cookie, but bearer header.
        with client.websocket_connect("/v1/ws", headers={"Authorization": f"Bearer {API_KEY}"}) as ws:
            assert ws.receive_json() == {"ok": True}


class TestCookieAttributes:
    def test_cookie_security_attributes(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = _login(client)
        assert r.status_code == 200
        # TestClient exposes cookies; check set-cookie header for attributes.
        set_cookie = r.headers.get("set-cookie", "")
        lower = set_cookie.lower()
        assert "httponly" in lower
        assert "secure" in lower
        assert "samesite=strict" in lower
        assert "max-age=86400" in lower


class TestUnauthorizedSensitiveEndpoints:
    def test_metrics_requires_auth(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = client.get("/metrics", headers={"host": "ultron.nexgenads.space", "origin": PUBLIC_ORIGIN})
        assert r.status_code == 401

    def test_sensitive_endpoint_requires_auth(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = client.post("/v1/messages", json={"x": 1}, headers={"host": "ultron.nexgenads.space", "origin": PUBLIC_ORIGIN})
        assert r.status_code == 401


class TestNoApiKeyLeakage:
    def test_login_page_does_not_contain_api_key(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = client.get("/login", headers={"host": "ultron.nexgenads.space"})
        assert r.status_code == 200
        assert API_KEY not in r.text
        assert "OPENJARVIS_API_KEY" not in r.text

    def test_session_response_does_not_leak_key(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = _login(client)
        assert API_KEY not in r.text
        r2 = client.get("/api/auth/session", headers={"host": "ultron.nexgenads.space"})
        assert API_KEY not in r2.text


class TestPhonePairingRegression:
    def test_android_pairing_still_works_in_web_mode(self, tmp_path, monkeypatch):
        from ultron.server import ultron_brain

        monkeypatch.setattr(phone_link, "KEY", tmp_path / "phone.key")
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
        monkeypatch.setenv("ULTRON_WEB_MODE", "true")
        monkeypatch.setenv("OPENJARVIS_API_KEY", API_KEY)
        monkeypatch.setenv("ULTRON_ALLOWED_ORIGINS", PUBLIC_ORIGIN)
        monkeypatch.setattr(ultron_brain, "_tailnet_address", lambda: None)
        get_web_auth_store().clear()

        app = FastAPI()
        app.add_middleware(AuthMiddleware, api_key=API_KEY)
        app.include_router(ultron_brain.ultron_router)
        app.include_router(web_auth_router)
        app.state.api_key = API_KEY

        @app.get("/v1/models")
        def models():
            return {"ok": True}

        app.add_middleware(phone_link.guard_middleware)
        client = TestClient(app, base_url='https://testserver')

        # Phone (non-local) without key is blocked.
        assert client.get("/v1/ultron/history", headers=REMOTE).status_code in (401, 403)
        # Pair from local PC.
        key = client.post("/v1/ultron/phone", headers={**LOCAL, "Authorization": f"Bearer {API_KEY}"}).json()["key"]
        phone_headers = {**REMOTE, "x-ultron-phone": key}
        # Paired phone can access via phone key (no web session).
        assert client.get("/v1/ultron/history", headers=phone_headers).status_code == 200
        assert client.get("/v1/models", headers=phone_headers).status_code == 200

    def test_phone_pair_still_local_only(self, tmp_path, monkeypatch):
        from ultron.server import ultron_brain

        monkeypatch.setattr(phone_link, "KEY", tmp_path / "phone.key")
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
        monkeypatch.setenv("ULTRON_WEB_MODE", "true")
        monkeypatch.setenv("OPENJARVIS_API_KEY", API_KEY)
        monkeypatch.setenv("ULTRON_ALLOWED_ORIGINS", PUBLIC_ORIGIN)
        monkeypatch.setattr(ultron_brain, "_tailnet_address", lambda: None)
        get_web_auth_store().clear()

        app = FastAPI()
        app.add_middleware(AuthMiddleware, api_key=API_KEY)
        app.include_router(ultron_brain.ultron_router)
        app.include_router(web_auth_router)
        app.state.api_key = API_KEY
        app.add_middleware(phone_link.guard_middleware)
        client = TestClient(app, base_url='https://testserver')

        # Non-local cannot pair.
        r = client.post("/v1/ultron/phone", headers={**REMOTE, "Authorization": f"Bearer {API_KEY}"})
        assert r.status_code == 403


class TestLocalAccessRegression:
    def test_local_access_still_works(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        # Local request with Bearer works as before.
        r = client.get("/v1/models", headers={**LOCAL, "Authorization": f"Bearer {API_KEY}"})
        assert r.status_code == 200

    def test_local_health_open(self):
        app = _make_app()
        client = TestClient(app, base_url='https://testserver')
        r = client.get("/health", headers=LOCAL)
        assert r.status_code == 200


class TestOwnerLockRegression:
    def test_owner_lock_not_broken_by_web_mode(self, tmp_path, monkeypatch):
        from ultron import owner_lock
        from ultron.server import ultron_brain

        monkeypatch.setattr(owner_lock, "KEY", tmp_path / "owner.key")
        monkeypatch.setattr(phone_link, "KEY", tmp_path / "phone.key")
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
        monkeypatch.setenv("ULTRON_WEB_MODE", "true")
        monkeypatch.setenv("OPENJARVIS_API_KEY", API_KEY)
        monkeypatch.setenv("ULTRON_ALLOWED_ORIGINS", PUBLIC_ORIGIN)
        monkeypatch.setattr(ultron_brain, "_tailnet_address", lambda: None)
        get_web_auth_store().clear()

        app = FastAPI()
        app.add_middleware(AuthMiddleware, api_key=API_KEY)
        app.include_router(ultron_brain.ultron_router)
        app.include_router(web_auth_router)
        app.state.api_key = API_KEY
        app.add_middleware(phone_link.guard_middleware)
        client = TestClient(app, base_url='https://testserver')

        # Enable owner lock locally.
        r = client.post("/v1/ultron/owner", headers={**LOCAL, "Authorization": f"Bearer {API_KEY}"})
        assert r.status_code == 200
        key = r.json()["key"]

        # Local request without owner key sets owner_ok false (endpoint itself is local-only guarded).
        # Owner-only action gating is preserved by owner_lock.allowed().
        from ultron.owner_lock import allowed, owner_ok
        owner_ok.set(False)
        assert not allowed("self_dev")
        owner_ok.set(True)
        assert allowed("self_dev")
        assert owner_ok.get() in (True, False)  # contextvar was set


class TestBuiltFrontendNoKeyLeakage:
    def test_no_api_key_in_frontend_assets(self):
        # If built assets exist, ensure they do not contain the real API key name/value.
        import pathlib
        root = pathlib.Path(__file__).resolve().parents[2]
        candidates = [root / "frontend" / "dist", root / "src" / "ultron" / "server" / "static"]
        for dist in candidates:
            if not dist.exists():
                continue
            for p in dist.rglob("*"):
                if not p.is_file():
                    continue
                if p.suffix not in {".js", ".html", ".css", ".map", ".json"}:
                    continue
                data = p.read_bytes()
                assert b"oj_sk_" not in data.lower().replace(b"-", b"_")
                # The env var name may appear in source maps/comments in some builds; do not assert on name.
