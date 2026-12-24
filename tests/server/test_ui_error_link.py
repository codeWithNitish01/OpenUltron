"""Brain failure messages carry a clickable link to the OpenUltron interface."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron import ultron_desktop
from ultron.server import ultron_brain as b


def test_ui_url_uses_api_port_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ULTRON_API_PORT", "8010")
    assert b._ui_url() == "http://127.0.0.1:8010/v1/ultron/ui"
    assert (
        b._ui_url("http://127.0.0.1:9000/")
        == "http://127.0.0.1:9000/v1/ultron/ui"
    )


@pytest.mark.parametrize(
    "exc",
    [
        RuntimeError("HTTP 401 Unauthorized: invalid api key"),
        RuntimeError("429 Too Many Requests: rate limit"),
        RuntimeError("404 model not found"),
        ConnectionError("connect timeout"),
        RuntimeError("weird kaboom"),
    ],
)
def test_explain_brain_error_appends_ui_link(exc: Exception) -> None:
    link = "http://127.0.0.1:8010/v1/ultron/ui"
    detail = b._explain_brain_error(exc, link)
    assert detail["ui_url"] == link
    assert f"Open Ultron: {link}" in detail["message"]


def test_ui_endpoint_focuses_existing_window(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(ultron_desktop, "_focus_hud", lambda: calls.append("focus") or True)
    monkeypatch.setattr(ultron_desktop, "open_hud", lambda: calls.append("open"))
    app = FastAPI()
    app.include_router(b.ultron_router)
    client = TestClient(app, base_url="http://127.0.0.1:8010")
    r = client.get("/v1/ultron/ui", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "/ultron"
    assert calls == ["focus"]


def test_ui_endpoint_launches_window_when_none_is_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(ultron_desktop, "_focus_hud", lambda: calls.append("focus") or False)
    monkeypatch.setattr(ultron_desktop, "open_hud", lambda: calls.append("open"))
    app = FastAPI()
    app.include_router(b.ultron_router)
    client = TestClient(app, base_url="http://127.0.0.1:8010")
    r = client.get("/v1/ultron/ui", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "/ultron"
    assert calls == ["focus", "open"]


def test_ui_endpoint_still_redirects_if_focus_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom() -> bool:
        raise RuntimeError("no window api")

    monkeypatch.setattr(ultron_desktop, "_focus_hud", boom)
    app = FastAPI()
    app.include_router(b.ultron_router)
    client = TestClient(app, base_url="http://127.0.0.1:8010")
    r = client.get("/v1/ultron/ui", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "/ultron"
