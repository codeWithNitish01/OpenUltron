"""OAuth callback CSRF (account-linking) regression tests.

Before this fix, no authorize flow sent a ``state`` parameter and the
callback exchanged *any* authorization code it was handed. An attacker who
obtained a code for their own account (victim's client_id, loopback
redirect_uri) could point the victim's browser at
``/v1/connectors/{id}/oauth/callback?code=<attacker code>`` -- a plain
cross-site GET -- and overwrite the victim's stored Google/Spotify/Strava
tokens with the attacker's account. The callback cannot check ``Origin``
(the provider redirects back cross-site), so ``state`` (single-use,
expiring, server-side, bound to the connector) plus PKCE where the
provider supports it are the defence.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Iterator
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest

fastapi = pytest.importorskip("fastapi", reason="requires the 'server' extra")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

_CLIENT_PAIR = "myid-123.apps.googleusercontent.com:GOCSPX-secret"
_FAKE_TOKENS = {
    "access_token": "ya29.REAL",
    "refresh_token": "1//REAL",
    "token_type": "Bearer",
    "expires_in": 3600,
}


@pytest.fixture(autouse=True)
def _clear_pending_flows() -> Iterator[None]:
    import ultron.connectors.oauth as oauth_mod

    with oauth_mod._PENDING_OAUTH_LOCK:
        oauth_mod._PENDING_OAUTH_FLOWS.clear()
    yield
    with oauth_mod._PENDING_OAUTH_LOCK:
        oauth_mod._PENDING_OAUTH_FLOWS.clear()


@pytest.fixture()
def hermetic_connectors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect connector credential paths into *tmp_path* (see the
    fixture of the same name in test_connectors_router_oauth.py)."""
    import importlib
    import sys

    import ultron.connectors.oauth as oauth_mod
    import ultron.core.config as config_mod
    import ultron.server.connectors_router as router_mod
    from ultron.core.registry import ConnectorRegistry

    conn_dir = tmp_path / "connectors"
    conn_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config_mod, "DEFAULT_CONFIG_DIR", tmp_path)
    monkeypatch.setattr(oauth_mod, "_CONNECTORS_DIR", conn_dir)
    monkeypatch.setattr(
        oauth_mod, "_SHARED_GOOGLE_CREDENTIALS_PATH", str(conn_dir / "google.json")
    )
    mods = [
        "ultron.connectors.gdrive",
        "ultron.connectors.gcalendar",
        "ultron.connectors.gcontacts",
        "ultron.connectors.gmail",
        "ultron.connectors.google_tasks",
        "ultron.connectors.spotify",
        "ultron.connectors.strava",
    ]
    ConnectorRegistry.clear()
    for name in mods:
        importlib.reload(importlib.import_module(name))
    router_mod._instances.clear()
    yield conn_dir
    router_mod._instances.clear()
    ConnectorRegistry.clear()
    monkeypatch.undo()
    for name in mods:
        module = sys.modules.get(name)
        if module is not None:
            importlib.reload(module)


@pytest.fixture()
def client(hermetic_connectors: Path) -> Iterator[TestClient]:
    from ultron.server.connectors_router import create_connectors_router

    app = FastAPI()
    app.include_router(create_connectors_router())
    with TestClient(app) as c:
        yield c


def _start(client: TestClient, connector_id: str) -> dict[str, list[str]]:
    resp = client.get(
        f"/v1/connectors/{connector_id}/oauth/start", follow_redirects=False
    )
    assert resp.status_code in (302, 307), resp.text
    return parse_qs(urlparse(resp.headers["location"]).query)


def _connect_google(client: TestClient) -> None:
    resp = client.post("/v1/connectors/gdrive/connect", json={"code": _CLIENT_PAIR})
    assert resp.status_code == 200, resp.text


# ---------------------------------------------------------------------------
# Router: /oauth/start mints state (+ PKCE), /oauth/callback enforces it
# ---------------------------------------------------------------------------


def test_callback_without_state_is_rejected_and_writes_nothing(
    client: TestClient, hermetic_connectors: Path
) -> None:
    """The attack: no /oauth/start, just an injected code."""
    import ultron.connectors.oauth as oauth_mod

    _connect_google(client)
    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS) as ex:
        resp = client.get("/v1/connectors/gdrive/oauth/callback?code=attacker-code")
    assert resp.status_code == 400, resp.text
    ex.assert_not_called()
    saved = json.loads((hermetic_connectors / "gmail.json").read_text())
    assert "access_token" not in saved


def test_callback_with_wrong_state_is_rejected(client: TestClient) -> None:
    import ultron.connectors.oauth as oauth_mod

    _connect_google(client)
    _start(client, "gdrive")  # a real flow exists, attacker does not know it
    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS) as ex:
        resp = client.get(
            "/v1/connectors/gdrive/oauth/callback?code=x&state=forged-state"
        )
    assert resp.status_code == 400, resp.text
    ex.assert_not_called()


def test_callback_with_expired_state_is_rejected(client: TestClient) -> None:
    import ultron.connectors.oauth as oauth_mod

    _connect_google(client)
    provider = oauth_mod.get_provider_for_connector("gdrive")
    assert provider is not None
    state, _ = oauth_mod.create_pending_oauth_flow(
        "gdrive",
        provider,
        "http://testserver/v1/connectors/gdrive/oauth/callback",
        ttl_seconds=-1,
    )
    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS) as ex:
        resp = client.get(f"/v1/connectors/gdrive/oauth/callback?code=x&state={state}")
    assert resp.status_code == 400, resp.text
    ex.assert_not_called()


def test_callback_state_is_single_use(client: TestClient) -> None:
    import ultron.connectors.oauth as oauth_mod

    _connect_google(client)
    state = _start(client, "gdrive")["state"][0]
    url = f"/v1/connectors/gdrive/oauth/callback?code=abc&state={state}"
    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS) as ex:
        assert client.get(url).status_code == 200
        replay = client.get(url)
    assert replay.status_code == 400, replay.text
    ex.assert_called_once()


def test_callback_state_bound_to_connector(client: TestClient) -> None:
    import ultron.connectors.oauth as oauth_mod

    _connect_google(client)
    state = _start(client, "gdrive")["state"][0]
    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS) as ex:
        resp = client.get(f"/v1/connectors/gmail/oauth/callback?code=x&state={state}")
    assert resp.status_code == 400, resp.text
    ex.assert_not_called()


def test_callback_with_correct_state_exchanges_with_pkce_verifier(
    client: TestClient, hermetic_connectors: Path
) -> None:
    import ultron.connectors.oauth as oauth_mod

    _connect_google(client)
    query = _start(client, "gdrive")
    state = query["state"][0]
    challenge = query["code_challenge"][0]
    assert query["code_challenge_method"] == ["S256"]

    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS) as ex:
        resp = client.get(
            f"/v1/connectors/gdrive/oauth/callback?code=abc&state={state}"
        )
    assert resp.status_code == 200, resp.text
    assert "Connected!" in resp.text
    # The verifier sent to the token endpoint must hash to the challenge
    # that was sent to the authorize endpoint.
    verifier = ex.call_args.kwargs["code_verifier"]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == challenge
    saved = json.loads((hermetic_connectors / "gmail.json").read_text())
    assert saved["access_token"] == "ya29.REAL"


def test_concurrent_starts_get_distinct_states_both_valid(
    client: TestClient,
) -> None:
    import ultron.connectors.oauth as oauth_mod

    _connect_google(client)
    first = _start(client, "gdrive")["state"][0]
    second = _start(client, "gdrive")["state"][0]
    assert first != second
    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS):
        for state in (first, second):
            resp = client.get(
                f"/v1/connectors/gdrive/oauth/callback?code=abc&state={state}"
            )
            assert resp.status_code == 200, resp.text


def test_strava_gets_state_without_pkce(client: TestClient) -> None:
    """Strava does not document PKCE; state still protects its callback."""
    import ultron.connectors.oauth as oauth_mod

    client.post("/v1/connectors/strava/connect", json={"code": "id:secret"})
    query = _start(client, "strava")
    assert query["state"][0]
    assert "code_challenge" not in query
    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS) as ex:
        resp = client.get(
            f"/v1/connectors/strava/oauth/callback?code=abc&state={query['state'][0]}"
        )
    assert resp.status_code == 200, resp.text
    assert ex.call_args.kwargs["code_verifier"] is None


def test_error_callback_escapes_html_and_burns_state(client: TestClient) -> None:
    import ultron.connectors.oauth as oauth_mod

    _connect_google(client)
    state = _start(client, "gdrive")["state"][0]
    resp = client.get(
        "/v1/connectors/gdrive/oauth/callback",
        params={"error": "<script>alert(1)</script>", "state": state},
    )
    assert resp.status_code == 400
    assert "<script>alert(1)</script>" not in resp.text
    assert "&lt;script&gt;" in resp.text
    # The denied flow's state cannot be replayed with a code afterwards.
    with patch.object(oauth_mod, "_exchange_token", return_value=_FAKE_TOKENS) as ex:
        replay = client.get(
            f"/v1/connectors/gdrive/oauth/callback?code=abc&state={state}"
        )
    assert replay.status_code == 400
    ex.assert_not_called()


# ---------------------------------------------------------------------------
# Pending-flow store + PKCE primitives
# ---------------------------------------------------------------------------


def test_pending_flow_store_lifecycle() -> None:
    from ultron.connectors.oauth import (
        OAUTH_PROVIDERS,
        consume_pending_oauth_flow,
        create_pending_oauth_flow,
    )

    google = OAUTH_PROVIDERS["google"]
    state, challenge = create_pending_oauth_flow(
        "gmail", google, "http://127.0.0.1/callback"
    )
    assert state and challenge
    # Wrong guesses neither match nor burn the real flow.
    assert consume_pending_oauth_flow("", "gmail") is None
    assert consume_pending_oauth_flow("nope", "gmail") is None
    flow = consume_pending_oauth_flow(state, "gmail")
    assert flow is not None
    assert flow.redirect_uri == "http://127.0.0.1/callback"
    assert flow.code_verifier
    # Single-use.
    assert consume_pending_oauth_flow(state, "gmail") is None


def test_pending_flow_store_is_bounded() -> None:
    import ultron.connectors.oauth as oauth_mod
    from ultron.connectors.oauth import OAUTH_PROVIDERS, create_pending_oauth_flow

    for _ in range(oauth_mod._MAX_PENDING_OAUTH_FLOWS + 10):
        create_pending_oauth_flow("gmail", OAUTH_PROVIDERS["google"], "http://x/cb")
    assert len(oauth_mod._PENDING_OAUTH_FLOWS) <= oauth_mod._MAX_PENDING_OAUTH_FLOWS


def test_pkce_pair_is_s256_of_verifier() -> None:
    from ultron.connectors.oauth import generate_pkce_pair

    verifier, challenge = generate_pkce_pair()
    assert 43 <= len(verifier) <= 128
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == challenge
    assert generate_pkce_pair()[0] != verifier


def test_build_google_auth_url_state_and_pkce_opt_in() -> None:
    from ultron.connectors.oauth import build_google_auth_url

    plain = build_google_auth_url("cid")
    assert "state=" not in plain and "code_challenge" not in plain
    full = build_google_auth_url("cid", state="s3cret", code_challenge="chal")
    assert "state=s3cret" in full
    assert "code_challenge=chal" in full
    assert "code_challenge_method=S256" in full


def test_token_exchange_sends_code_verifier() -> None:
    from ultron.connectors.oauth import (
        OAUTH_PROVIDERS,
        _exchange_token,
        exchange_google_token,
    )

    mock_resp = MagicMock()
    mock_resp.json.return_value = dict(_FAKE_TOKENS)
    mock_resp.raise_for_status = MagicMock()
    with patch("httpx.post", return_value=mock_resp) as post:
        _exchange_token(
            OAUTH_PROVIDERS["spotify"],
            "code",
            "cid",
            "secret",
            "http://127.0.0.1:8888/callback",
            code_verifier="verifier-123",
        )
        assert post.call_args.kwargs["data"]["code_verifier"] == "verifier-123"
        exchange_google_token("code", "cid", "secret", code_verifier="verifier-456")
        assert post.call_args.kwargs["data"]["code_verifier"] == "verifier-456"
        # No verifier -> parameter omitted (Strava / legacy callers).
        _exchange_token(
            OAUTH_PROVIDERS["strava"], "code", "cid", "secret", "http://x/cb"
        )
        assert "code_verifier" not in post.call_args.kwargs["data"]


# ---------------------------------------------------------------------------
# CLI localhost callback server (_wait_for_callback_code)
# ---------------------------------------------------------------------------


def test_localhost_callback_ignores_wrong_state_and_path() -> None:
    import socket
    import threading
    import urllib.error
    import urllib.request

    from ultron.connectors.oauth import _wait_for_callback_code, new_oauth_state

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    state = new_oauth_state()
    result: dict[str, Any] = {}

    def _wait() -> None:
        try:
            result["code"] = _wait_for_callback_code(
                host="127.0.0.1",
                port=port,
                path="/callback",
                timeout=10,
                expected_state=state,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced via assert below
            result["error"] = exc

    thread = threading.Thread(target=_wait, daemon=True)
    thread.start()

    def _get(path: str) -> int:
        for _ in range(50):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}{path}", timeout=2
                ) as resp:
                    return resp.status
            except urllib.error.HTTPError as exc:
                return exc.code
            except OSError:
                threading.Event().wait(0.1)
        raise AssertionError(f"callback server never answered {path}")

    # Injected code with no/wrong state, and a hit on the wrong path, are
    # refused and do not complete (or abort) the flow.
    assert _get("/callback?code=attacker") == 400
    assert _get("/callback?code=attacker&state=forged") == 400
    assert _get(f"/other?code=attacker&state={state}") == 400
    assert _get("/callback?error=access_denied") == 400
    assert thread.is_alive()
    # The real provider redirect completes it.
    assert _get(f"/callback?code=real-code&state={state}") == 200
    thread.join(timeout=5)
    assert result == {"code": "real-code"}
