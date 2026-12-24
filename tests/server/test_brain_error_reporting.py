"""Tests for plain-language brain error explanations and the diagnostics endpoint."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import json

from ultron.server import ultron_brain as b


@pytest.fixture(autouse=True)
def _reset_brain_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(b._BRAIN, "model", "")
    monkeypatch.setitem(b._BRAIN, "ms", 0)
    monkeypatch.delitem(b._BRAIN, "t", raising=False)


def test_explain_auth_error_mentions_provider_and_setup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ULTRON_PROVIDER", "custom")
    detail = b._explain_brain_error(
        RuntimeError("HTTP 401 Unauthorized: invalid api key")
    )
    assert detail["cause"] == "auth"
    assert "401" in detail["message"]
    assert "custom" in detail["message"]
    assert any("setup" in s for s in detail["steps"])
    assert detail["provider"] == "custom"


def test_explain_rate_limit_error() -> None:
    detail = b._explain_brain_error(RuntimeError("429 Too Many Requests: rate limit"))
    assert detail["cause"] == "rate-limit"
    assert "local model" in detail["message"].lower()
    assert "ultron doctor --try" in detail["steps"]


def test_explain_not_found_error() -> None:
    detail = b._explain_brain_error(RuntimeError("404 model not found"))
    assert detail["cause"] == "not-found"
    assert "404" in detail["message"]


def test_explain_connection_error() -> None:
    detail = b._explain_brain_error(ConnectionError("connect timeout"))
    assert detail["cause"] == "connection"
    assert "Couldn't reach" in detail["message"]


def test_explain_bad_url_error() -> None:
    exc = ValueError("Invalid URL '0.0.0.0:11434': missing an 'http://'")
    detail = b._explain_brain_error(exc)
    assert detail["cause"] == "bad-url"
    assert "OLLAMA_HOST" in detail["message"]


def test_explain_nobrain_keeps_its_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ULTRON_PROVIDER", "custom")
    exc = b._NoBrain("No cloud brain: ULTRON_API_KEY is not set.")
    detail = b._explain_brain_error(exc, "http://127.0.0.1:8010/v1/ultron/ui")
    assert detail["cause"] == "no-brain"
    assert detail["message"].startswith("No cloud brain: ULTRON_API_KEY is not set.")
    assert detail["message"].endswith(
        "Open Ultron: http://127.0.0.1:8010/v1/ultron/ui"
    )
    assert detail["ui_url"] == "http://127.0.0.1:8010/v1/ultron/ui"


def test_explain_unknown_error_still_names_the_error() -> None:
    detail = b._explain_brain_error(RuntimeError("weird kaboom"))
    assert detail["cause"] == "error"
    assert "weird kaboom" in detail["message"]
    assert detail["error"] == "weird kaboom"


def test_diagnostics_endpoint_reports_local_and_cloud_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ULTRON_PROVIDER", "custom")
    monkeypatch.setenv("ULTRON_API_BASE", "https://example.invalid/v1")
    monkeypatch.setenv("ULTRON_API_KEY", "sk-test-1234567890")
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:11434")
    monkeypatch.setattr(b, "LOCAL_MODEL", "qwen3:4b")
    monkeypatch.setattr(b, "LOCAL_URL", "http://127.0.0.1:11434")

    app = FastAPI()
    app.include_router(b.ultron_router)
    client = TestClient(app)
    r = client.get("/v1/ultron/diagnostics")
    assert r.status_code == 200
    data = r.json()
    assert data["provider"] == "custom"
    assert data["cloud_url"].startswith("https://example.invalid/v1")
    assert data["cloud_auth_set"] is True
    assert data["local_model"] == "qwen3:4b"
    assert data["local_url"] == "http://127.0.0.1:11434"
    assert data["ollama_host_env"] == "http://127.0.0.1:11434"
    # never leaks the key itself
    assert "sk-test-1234567890" not in r.text


def test_reply_stream_error_frame_carries_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ULTRON_PROVIDER", "custom")

    def boom(*_args, **_kwargs):
        raise RuntimeError("HTTP 401 Unauthorized: invalid api key")

    monkeypatch.setattr(b, "reply_events", boom)
    app = FastAPI()
    app.include_router(b.ultron_router)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    r = client.post(
        "/v1/ultron/reply/stream",
        json={
            "conversation_id": "t-err",
            "messages": [{"role": "user", "content": "hello"}],
            "events": True,
        },
    )
    assert r.status_code == 200
    frames = [
        json.loads(line[1:])
        for line in r.text.split("\n")
        if line.startswith(b.EVENT_MARK)
    ]
    errors = [f for f in frames if f.get("type") == "error"]
    assert len(errors) == 1
    detail = errors[0]["detail"]
    assert detail["cause"] == "auth"
    assert "401" in detail["message"]
    assert "custom" in detail["message"]
    assert any("setup" in s for s in detail["steps"])
    assert "Sorry, something went wrong there." not in r.text
    assert "HTTP 401" in detail["error"]
