"""The local chat and vision models are chosen from what Ollama actually has
installed, instead of a hardcoded qwen3.5:2b id (issue #221)."""

from __future__ import annotations


from ultron.server import assistant_tools, ultron_brain


def test_pick_local_model_prefers_installed_preferred(monkeypatch):
    monkeypatch.setattr(
        ultron_brain, "_installed_ollama_models", lambda: ["gemma3:4b", "qwen3:4b"]
    )
    monkeypatch.setenv("OMNIROUTE_LOCAL_FALLBACK", "gemma3:4b")
    assert ultron_brain._pick_local_model("qwen3:4b") == "qwen3:4b"


def test_pick_local_model_uses_fallback_when_preferred_missing(monkeypatch):
    monkeypatch.setattr(
        ultron_brain, "_installed_ollama_models", lambda: ["gemma3:4b", "qwen3:4b"]
    )
    monkeypatch.setenv("OMNIROUTE_LOCAL_FALLBACK", "gemma3:4b")
    assert ultron_brain._pick_local_model("qwen3.5:2b") == "gemma3:4b"


def test_pick_local_model_uses_first_installed_when_no_config(monkeypatch):
    monkeypatch.setattr(
        ultron_brain, "_installed_ollama_models", lambda: ["llama3.2:3b", "qwen3:4b"]
    )
    monkeypatch.delenv("OMNIROUTE_LOCAL_FALLBACK", raising=False)
    assert ultron_brain._pick_local_model("qwen3.5:2b") == "llama3.2:3b"


def test_pick_local_model_keeps_preferred_when_ollama_is_down(monkeypatch):
    monkeypatch.setattr(ultron_brain, "_installed_ollama_models", lambda: [])
    assert ultron_brain._pick_local_model("my-model:1b") == "my-model:1b"
    assert ultron_brain._pick_local_model("") == "qwen3.5:2b"


class _TagsResponse:
    def __init__(self, names):
        self._names = names

    def raise_for_status(self):
        return None

    def json(self):
        return {"models": [{"name": n} for n in self._names]}


def _install_tags(monkeypatch, names):
    monkeypatch.setattr(
        assistant_tools.httpx, "get", lambda *a, **k: _TagsResponse(names)
    )


def test_vision_model_prefers_installed_config(monkeypatch):
    _install_tags(monkeypatch, ["gemma3:4b", "qwen3:4b"])
    monkeypatch.setenv("ULTRON_VISION_MODEL", "gemma3:4b")
    assert assistant_tools._pick_vision_model() == "gemma3:4b"


def test_vision_model_swaps_a_missing_config_for_an_installed_one(monkeypatch):
    _install_tags(monkeypatch, ["gemma3:4b", "qwen3:4b"])
    monkeypatch.setenv("ULTRON_VISION_MODEL", "qwen3.5:2b")
    monkeypatch.setenv("OMNIROUTE_LOCAL_FALLBACK", "qwen3:4b")
    assert assistant_tools._pick_vision_model() == "qwen3:4b"

    monkeypatch.delenv("OMNIROUTE_LOCAL_FALLBACK", raising=False)
    assert assistant_tools._pick_vision_model() == "gemma3:4b"


def test_vision_model_keeps_config_when_ollama_unreachable(monkeypatch):
    def fail(*_a, **_k):
        raise OSError("connection refused")

    monkeypatch.setattr(assistant_tools.httpx, "get", fail)
    monkeypatch.setenv("ULTRON_VISION_MODEL", "gemma3:4b")
    assert assistant_tools._pick_vision_model() == "gemma3:4b"


def test_vision_model_defaults_without_config(monkeypatch):
    _install_tags(monkeypatch, [])
    monkeypatch.delenv("ULTRON_VISION_MODEL", raising=False)
    assert assistant_tools._pick_vision_model() == "qwen3.5:2b"
