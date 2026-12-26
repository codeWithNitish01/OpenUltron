"""The UI's "Local only" option sends ``model="local"``; the server resolves that
alias to an installed local model instead of failing with
"Model 'qwen3.5:2b' not found in any engine". Any other unknown id stays an error:
it is a wrong name, not a request for the local model."""

from __future__ import annotations

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from ultron.core.config import UltronConfig  # noqa: E402
from ultron.engine.multi import MultiEngine  # noqa: E402
from ultron.server.app import create_app  # noqa: E402
from ultron.server.routes import _installed_ollama_models  # noqa: E402


class _FakeEngine:
    def __init__(self, engine_id: str, models: list[str], is_cloud: bool = False):
        self.engine_id = engine_id
        self._models = models
        self.is_cloud = is_cloud
        self.calls: list[tuple[str, str]] = []

    def list_models(self) -> list[str]:
        return list(self._models)

    def generate(self, messages, *, model, temperature=0.7, max_tokens=1024, **kw):
        self.calls.append(("generate", model))
        return {
            "content": f"reply from {model}",
            "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
            "model": model,
            "finish_reason": "stop",
        }


@pytest.fixture(autouse=True)
def _no_app_startup_threads(monkeypatch):
    """create_app() starts the reminder scheduler, which sleeps; a test that stubs
    time.sleep would otherwise see its 15 s in a list it is asserting on."""
    from ultron.server import app_tracker, assistant_tools

    monkeypatch.setattr(assistant_tools, "start", lambda: None)
    monkeypatch.setattr(app_tracker, "start", lambda: None)


def _cfg():
    cfg = UltronConfig()
    cfg.analytics.enabled = False
    cfg.traces.enabled = False
    cfg.security.enabled = False
    return cfg


def _app(ollama_models: list[str]):
    ollama = _FakeEngine("ollama", ollama_models)
    cloud = _FakeEngine("cloud", ["gpt-4o"], is_cloud=True)
    multi = MultiEngine([("cloud", cloud), ("ollama", ollama)])
    return create_app(multi, "gemma3:4b", config=_cfg()), ollama, cloud


def test_installed_ollama_models_reads_only_the_ollama_entry():
    ollama = _FakeEngine("ollama", ["gemma3:4b", "qwen3:4b"])
    cloud = _FakeEngine("cloud", ["gpt-4o"], is_cloud=True)
    multi = MultiEngine([("cloud", cloud), ("ollama", ollama)])
    assert [m.name for m in _installed_ollama_models(multi)] == [
        "gemma3:4b",
        "qwen3:4b",
    ]


def test_local_alias_resolves_to_installed_ollama_model(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_LOCAL_FALLBACK", "qwen3:4b")
    app, ollama, cloud = _app(["gemma3:4b", "qwen3:4b"])
    client = TestClient(app)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "local", "messages": [{"role": "user", "content": "Say OK"}]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["choices"][0]["message"]["content"] == "reply from qwen3:4b"
    assert ollama.calls == [("generate", "qwen3:4b")]
    assert cloud.calls == []


def test_local_alias_never_picks_an_embedding_model(monkeypatch):
    """It cannot chat, so answering with it failed every question."""
    monkeypatch.delenv("OMNIROUTE_LOCAL_FALLBACK", raising=False)
    app, ollama, cloud = _app(["nomic-embed-text:latest", "qwen3:4b"])
    client = TestClient(app)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "local", "messages": [{"role": "user", "content": "Say OK"}]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["choices"][0]["message"]["content"] == "reply from qwen3:4b"
    assert ollama.calls == [("generate", "qwen3:4b")]


def test_unknown_model_id_is_an_error():
    """A wrong name is not a request for the local model."""
    app, ollama, cloud = _app(["gemma3:4b"])
    client = TestClient(app)

    with pytest.raises(ValueError, match="not found in any engine"):
        client.post(
            "/v1/chat/completions",
            json={
                "model": "qwen3.5:2b",
                "messages": [{"role": "user", "content": "Say OK"}],
            },
        )
    assert ollama.calls == []
    assert cloud.calls == []


def test_known_cloud_model_is_not_rewritten():
    app, ollama, cloud = _app(["gemma3:4b"])
    client = TestClient(app)

    resp = client.post(
        "/v1/chat/completions",
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Say OK"}]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["choices"][0]["message"]["content"] == "reply from gpt-4o"
    assert cloud.calls == [("generate", "gpt-4o")]
