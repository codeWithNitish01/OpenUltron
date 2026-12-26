"""Runtime brain settings: HUD provider/model/local-model switching without a
restart."""

from __future__ import annotations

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
        brain_settings, "keys_file", lambda: tmp_path / "cloud-keys.env"
    )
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

    # Persisted in cloud-keys.env, the same file --setup writes: one store, not two.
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


def test_switching_provider_resets_the_old_api_base(client: TestClient) -> None:
    """Point 1: the NVIDIA key must not go to the custom provider's address."""
    r = client.post(
        "/v1/ultron/settings",
        json={"provider": "custom", "api_base": "https://api.test/v1"},
    )
    assert r.json()["cloud_url"] == "https://api.test/v1/chat/completions"

    r = client.post("/v1/ultron/settings", json={"provider": "nvidia"})
    assert r.status_code == 200
    data = r.json()
    assert data["api_base"] == ""
    assert data["cloud_url"].startswith("https://integrate.api.nvidia.com")


def test_mode_change_keeps_a_provider_that_only_the_environment_sets(
    client: TestClient,
) -> None:
    """Point 4: saving one setting must not drop another."""
    assert client.get("/v1/ultron/settings").json()["provider"] == "custom"
    r = client.post("/v1/ultron/settings", json={"mode": "local-only"})
    assert r.status_code == 200
    # The environment-only provider survives, though this save did not name it.
    assert os.environ["ULTRON_PROVIDER"] == "custom"
    assert b.current_provider() == "custom"
    assert r.json()["provider"] == "custom"


def test_setup_edit_after_a_save_is_not_ignored(client: TestClient) -> None:
    """Point 5: cloud-keys.env is the store, so --setup's edit is the one used."""
    client.post("/v1/ultron/settings", json={"cloud_model": "one-model"})
    keys = brain_settings.keys_file()
    text = keys.read_text(encoding="utf-8")
    assert "ULTRON_BRAIN_MODEL=one-model" in text
    # What Start Ultron.cmd --setup does: a plain edit of the same file.
    keys.write_text(
        text.replace("ULTRON_BRAIN_MODEL=one-model", "ULTRON_BRAIN_MODEL=setup-model"),
        encoding="utf-8",
    )
    os.utime(keys, (1, 1))  # a coarser mtime still has to invalidate the cache
    assert b.current_cloud_model() == "setup-model"


def test_a_replaced_key_is_used_without_a_restart(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point 6: the old copy in the environment must not shadow the new one."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-old")
    r = client.post(
        "/v1/ultron/settings", json={"provider": "openai", "api_key": "sk-new"}
    )
    assert r.status_code == 200
    assert os.environ["OPENAI_API_KEY"] == "sk-new"
    url, headers, _model = b._endpoint("gpt-6-luna")
    assert headers["Authorization"] == "Bearer sk-new"


@pytest.mark.parametrize(
    "field,value",
    [
        ("cloud_model", "x\nOLLAMA_HOST=evil"),
        ("local_model", "x\rULTRON_PROVIDER=openai"),
        ("vision_model", "x\x00y"),
        ("cloud_model", '"quoted"'),
    ],
)
def test_a_value_that_would_add_a_line_is_refused(
    client: TestClient, field: str, value: str
) -> None:
    """Point 7: cloud_model="x\\nOLLAMA_HOST=..." must not write a second setting."""
    keys = brain_settings.keys_file()
    before = keys.read_text(encoding="utf-8") if keys.exists() else ""
    r = client.post("/v1/ultron/settings", json={field: value})
    assert r.status_code == 400
    after = keys.read_text(encoding="utf-8") if keys.exists() else ""
    assert after == before
    assert "OLLAMA_HOST=evil" not in after


def test_an_api_key_with_a_line_break_is_refused(client: TestClient) -> None:
    """Point 7: the key field is validated too, not only the settings."""
    r = client.post(
        "/v1/ultron/settings",
        json={"provider": "openai", "api_key": "sk-new\nULTRON_PROVIDER=evil"},
    )
    assert r.status_code == 400
    assert "ULTRON_PROVIDER=evil" not in brain_settings.keys_file().read_text(
        encoding="utf-8"
    )


def test_cloud_fallback_does_not_re_enter_local_only_mode(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point 3: allow_cloud_fallback used to call _chat_stream, which saw
    local-only mode and called it again until the stack ran out."""
    local_calls: list[int] = []

    def broken_local(messages, *args, **kwargs):
        local_calls.append(1)
        raise httpx.ConnectError("refused")
        yield  # pragma: no cover

    cloud_calls: list[str] = []

    def no_cloud(*args, **kwargs):
        cloud_calls.append("cloud")
        raise httpx.ConnectError("no cloud either")

    monkeypatch.setattr(b, "_local_stream", broken_local)
    monkeypatch.setattr(b.httpx, "stream", no_cloud)
    client.post(
        "/v1/ultron/settings",
        json={
            "mode": "local-only",
            "local_model": "qwen3:4b",
            "allow_cloud_fallback": True,
        },
    )
    with pytest.raises(b._NoBrain):
        list(b._chat_stream([{"role": "user", "content": "hi"}]))
    assert local_calls == [1]  # the local model is tried once, not in a loop
    assert cloud_calls == ["cloud"]


def test_pilot_keeps_the_screen_local_in_local_only_mode(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point 2: Pilot called _endpoint() directly and sent the screen to the cloud."""
    from ultron.server import pilot_mode

    def local(messages, *args, **kwargs):
        yield "local only"

    def no_cloud(*args, **kwargs):
        raise AssertionError("Pilot must not reach the cloud in local-only mode")

    monkeypatch.setattr(b, "_local_stream", local)
    monkeypatch.setattr(b.httpx, "stream", no_cloud)
    client.post("/v1/ultron/settings", json={"mode": "local-only"})
    assert b.local_only_mode() is True
    assert "".join(pilot_mode._stream([{"role": "user", "content": "hi"}])) == (
        "local only"
    )


def test_with_the_owner_lock_on_only_the_owner_changes_settings(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A locked instance refuses provider/key changes (and the model test) to
    everyone but the owner, as /v1/ultron/tools already does."""
    from ultron import owner_lock

    monkeypatch.setattr(owner_lock, "KEY", tmp_path / "owner.key")
    key = owner_lock.enable()
    assert (
        client.post("/v1/ultron/settings", json={"provider": "openrouter"}).status_code
        == 403
    )
    assert client.post("/v1/ultron/test", json={"target": "local"}).status_code == 403
    owner = {"x-ultron-owner": key}
    assert (
        client.post(
            "/v1/ultron/settings", json={"provider": "openrouter"}, headers=owner
        ).status_code
        == 200
    )
