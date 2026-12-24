"""Runtime brain settings: HUD provider/model/local-model switching without a
restart."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import brain_settings
from ultron.server import ultron_brain as b


_MANAGED_ENV = (
    "ULTRON_PROVIDER",
    "ULTRON_API_BASE",
    "ULTRON_BRAIN_MODEL",
    "OMNIROUTE_LOCAL_FALLBACK",
    "ULTRON_VISION_MODEL",
    "ULTRON_BRAIN_MODE",
    "ULTRON_ALLOW_CLOUD_FALLBACK",
    "OLLAMA_HOST",
    "ULTRON_API_KEY",
    "OPENAI_API_KEY",
)


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        brain_settings, "settings_file", lambda: tmp_path / "brain-settings.json"
    )
    monkeypatch.setattr(brain_settings, "keys_file", lambda: tmp_path / "cloud-keys.env")
    monkeypatch.setattr(
        b, "_installed_local_models", lambda *a: ["qwen3:4b", "gemma3:4b"]
    )
    monkeypatch.setattr(b, "LOCAL_MODEL", "qwen3.5:2b")
    saved_env = {k: os.environ.get(k) for k in _MANAGED_ENV}
    monkeypatch.setenv("ULTRON_PROVIDER", "custom")
    monkeypatch.setenv("ULTRON_API_BASE", "https://api.test/v1")
    for key in _MANAGED_ENV[2:]:
        monkeypatch.delenv(key, raising=False)
    yield tmp_path
    # apply_env() writes os.environ directly; undo it so nothing leaks to other tests.
    for key, value in saved_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(b.ultron_router)
    return TestClient(app, base_url="http://127.0.0.1:8010")


def test_get_settings_reports_effective_values_without_secrets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ULTRON_API_KEY", "sk-secret-value")
    r = client.get("/v1/ultron/settings")
    assert r.status_code == 200
    data = r.json()
    assert data["provider"] == "custom"
    assert data["local_model"] == "qwen3.5:2b"
    assert data["local_models"] == ["qwen3:4b", "gemma3:4b"]
    assert data["mode"] == "cloud-first"
    assert data["allow_cloud_fallback"] is False
    assert data["cloud_auth_set"] is True
    assert "sk-secret-value" not in r.text
    provider_names = {p["name"] for p in data["providers"]}
    assert {"openai", "gemini", "openrouter", "nvidia", "custom"} <= provider_names


def test_post_settings_saves_and_applies_without_restart(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = client.post(
        "/v1/ultron/settings",
        json={
            "provider": "openrouter",
            "cloud_model": "nvidia/nemotron-3.5-lightning:free",
            "local_model": "qwen3:4b",
            "mode": "local-only",
            "allow_cloud_fallback": True,
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert data["provider"] == "openrouter"
    assert data["local_model"] == "qwen3:4b"
    assert data["mode"] == "local-only"
    assert data["allow_cloud_fallback"] is True

    # Runtime resolution picks up the change without restarting the server.
    assert b.current_local_model() == "qwen3:4b"
    assert b.current_provider() == "openrouter"
    assert b.local_only_mode() is True
    assert b.allow_cloud_fallback() is True

    # Persisted both as JSON and mirrored into cloud-keys.env.
    saved = json.loads(brain_settings.settings_file().read_text(encoding="utf-8"))
    assert saved["local_model"] == "qwen3:4b"
    env_text = brain_settings.keys_file().read_text(encoding="utf-8")
    assert "OMNIROUTE_LOCAL_FALLBACK=qwen3:4b" in env_text
    assert "ULTRON_PROVIDER=openrouter" in env_text
    assert "ULTRON_BRAIN_MODE=local-only" in env_text
    assert "ULTRON_ALLOW_CLOUD_FALLBACK=true" in env_text


def test_api_key_is_write_only_and_never_returned(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = client.post(
        "/v1/ultron/settings",
        json={"provider": "openai", "api_key": "sk-live-abcdefghijklmnop"},
    )
    assert r.status_code == 200
    assert "sk-live-abcdefghijklmnop" not in r.text
    assert brain_settings.key_is_set("openai") is True
    env_text = brain_settings.keys_file().read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=sk-live-abcdefghijklmnop" in env_text

    got = client.get("/v1/ultron/settings")
    assert "sk-live-abcdefghijklmnop" not in got.text
    assert any(
        p["name"] == "openai" and p["key_set"] is True for p in got.json()["providers"]
    )


def test_update_preserves_other_keys_in_cloud_keys_env(client: TestClient) -> None:
    keys = brain_settings.keys_file()
    keys.write_text(
        "# comment\nGMAIL_ADDRESS=me@example.com\nULTRON_PROVIDER=custom\n",
        encoding="utf-8",
    )
    r = client.post("/v1/ultron/settings", json={"local_model": "qwen3:4b"})
    assert r.status_code == 200
    text = keys.read_text(encoding="utf-8")
    assert "GMAIL_ADDRESS=me@example.com" in text
    assert "OMNIROUTE_LOCAL_FALLBACK=qwen3:4b" in text
    assert text.count("OMNIROUTE_LOCAL_FALLBACK=") == 1
    # Updating again replaces the line instead of appending a duplicate.
    client.post("/v1/ultron/settings", json={"local_model": "gemma3:4b"})
    text = keys.read_text(encoding="utf-8")
    assert "OMNIROUTE_LOCAL_FALLBACK=gemma3:4b" in text
    assert text.count("OMNIROUTE_LOCAL_FALLBACK=") == 1


def test_post_settings_rejects_unknown_provider_and_mode(client: TestClient) -> None:
    bad_provider = client.post("/v1/ultron/settings", json={"provider": "nope"})
    assert bad_provider.status_code == 400
    bad_mode = client.post("/v1/ultron/settings", json={"mode": "weird"})
    assert bad_mode.status_code == 400


def test_ollama_host_is_normalized(client: TestClient) -> None:
    r = client.post("/v1/ultron/settings", json={"ollama_host": "0.0.0.0"})
    assert r.status_code == 200
    assert r.json()["local_url"] == "http://localhost:11434"
    assert b.current_local_url() == "http://localhost:11434"


def test_models_lists_local_and_cloud_presets(client: TestClient) -> None:
    r = client.get("/v1/ultron/models")
    assert r.status_code == 200
    data = r.json()
    assert data["local"] == ["qwen3:4b", "gemma3:4b"]
    assert "openai" in data["cloud"]


def test_local_only_mode_uses_local_model_and_gated_cloud_fallback(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def fake_local(messages, *args, **kwargs):
        calls.append("local")
        return {"role": "assistant", "content": "local answer"}

    monkeypatch.setattr(b, "_local", fake_local)
    client.post(
        "/v1/ultron/settings", json={"mode": "local-only", "local_model": "qwen3:4b"}
    )
    out = b._chat([{"role": "user", "content": "hi"}], tools=False)
    assert out["content"] == "local answer"
    assert calls == ["local"]


def test_local_only_without_cloud_fallback_raises_clear_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pytest

    def broken_local(messages, *args, **kwargs):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(b, "_local", broken_local)
    client.post(
        "/v1/ultron/settings",
        json={
            "mode": "local-only",
            "local_model": "qwen3:4b",
            "allow_cloud_fallback": False,
        },
    )
    with pytest.raises(httpx.ConnectError):
        b._chat([{"role": "user", "content": "hi"}], tools=False)


def test_test_endpoint_local_reports_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict] = []

    def fake_post(url, *, json, timeout=None, headers=None, **kw):
        seen.append(json)
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": "OK"}},
            request=httpx.Request("POST", "http://127.0.0.1:11434/api/chat"),
        )

    monkeypatch.setattr(b.httpx, "post", fake_post)
    r = client.post("/v1/ultron/test", json={"target": "local", "model": "qwen3:4b"})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["model"] == "qwen3:4b"
    assert data["answer"] == "OK"
    assert seen[0]["model"] == "qwen3:4b"


def test_test_endpoint_reports_failure_instead_of_raising(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_post(*args, **kwargs):
        raise httpx.ConnectError("no ollama")

    monkeypatch.setattr(b.httpx, "post", fake_post)
    r = client.post("/v1/ultron/test", json={"target": "local"})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is False
    assert "ConnectError" in data["error"]
