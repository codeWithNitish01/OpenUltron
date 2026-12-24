"""Tests for 'Local only' model resolution in OpenUltron serve.py."""

from __future__ import annotations

from ultron.cli.serve import _resolve_local_only_model, _resolve_server_model
from ultron.core.config import UltronConfig


class _FakeEngine:
    """Fake engine for testing that mimics an Ollama engine's list_models()."""

    def __init__(self, models: list[str] | None = None) -> None:
        self._models = models or []

    def list_models(self) -> list[str]:
        return self._models


def _make_cfg(
    server_model: str | None = None,
    default_model: str | None = None,
    fallback_model: str | None = None,
) -> UltronConfig:
    """Helper to create a UltronConfig with specified model settings."""
    cfg = UltronConfig()
    if server_model is not None:
        cfg.server.model = server_model
    if default_model is not None:
        cfg.intelligence.default_model = default_model
    if fallback_model is not None:
        cfg.intelligence.fallback_model = fallback_model
    return cfg


class TestResolveLocalOnlyModel:
    """Tests for _resolve_local_only_model helper."""

    def test_local_only_with_ollama_model_fallback(
        self,
    ) -> None:
        """When 'Local only' with qwen3.5:2b requested but only qwen3:4b installed,
        resolves to the installed Ollama model qwen3:4b."""
        cfg = _make_cfg(
            server_model="qwen3.5:2b",
            default_model="qwen3.5:2b",
            fallback_model="qwen3.5:2b",
        )
        model = _resolve_local_only_model(
            "qwen3.5:2b",
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine(["qwen3:4b"]),
            all_models={"ollama": ["qwen3:4b"], "multi": ["qwen3:4b"]},
        )
        assert model == "qwen3:4b", f"Expected qwen3:4b, got {model!r}"

    def test_local_only_with_omniroute_fallback(
        self,
    ) -> None:
        """When OMNIROUTE_LOCAL_FALLBACK is set and available, it is preferred."""
        import os

        os.environ["OMNIROUTE_LOCAL_FALLBACK"] = "qwen3.5:2b"
        try:
            cfg = _make_cfg(
                server_model="qwen3.5:2b",
                default_model="qwen3.5:2b",
                fallback_model="qwen3.5:2b",
            )
            model = _resolve_local_only_model(
                "qwen3.5:2b",
                config=cfg,
                engine_name="multi",
                engine=_FakeEngine(["other-model"]),
                all_models={"ollama": ["qwen3.5:2b"], "multi": ["other-model"]},
            )
            assert model == "qwen3.5:2b", f"Expected qwen3.5:2b (OMNIROUTE fallback), got {model!r}"
        finally:
            del os.environ["OMNIROUTE_LOCAL_FALLBACK"]

    def test_local_only_first_installed_ollama_model(
        self,
    ) -> None:
        """When no OMNIROUTE_LOCAL_FALLBACK, resolves to first installed Ollama model."""
        cfg = _make_cfg(
            server_model="qwen3.5:2b",
            default_model="qwen3.5:2b",
            fallback_model="qwen3.5:2b",
        )
        model = _resolve_local_only_model(
            "qwen3.5:2b",
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine(["some-model"]),
            all_models={
                "ollama": ["llama3.2:3b", "qwen3:4b"],
                "multi": ["some-model"],
            },
        )
        assert model == "llama3.2:3b", f"Expected llama3.2:3b (first Ollama), got {model!r}"

    def test_local_only_no_engines_has_models(self) -> None:
        """When no engine has models, returns "" so serve.py prints its error."""
        cfg = _make_cfg(
            server_model="qwen3.5:2b",
            default_model="qwen3.5:2b",
            fallback_model="qwen3.5:2b",
        )
        model = _resolve_local_only_model(
            "qwen3.5:2b",
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine([]),
            all_models={},
        )
        assert model == "", f"Expected '', got {model!r}"

    def test_local_only_non_cloud_engine_fallback(
        self,
    ) -> None:
        """When no Ollama models available, falls back to first non-cloud engine model."""
        cfg = _make_cfg(
            server_model="qwen3.5:2b",
            default_model="qwen3.5:2b",
            fallback_model="qwen3.5:2b",
        )
        model = _resolve_local_only_model(
            "qwen3.5:2b",
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine(["some-model"]),
            all_models={
                "cloud": ["gpt-4"],
                "vllm": ["llama3.2:3b"],
            },
        )
        assert model == "llama3.2:3b", f"Expected llama3.2:3b (first non-cloud), got {model!r}"

    def test_local_only_cloud_only_no_local_fallback(self) -> None:
        """When only cloud models exist, returns "" (no local engines have models)."""
        cfg = _make_cfg(
            server_model="qwen3.5:2b",
            default_model="qwen3.5:2b",
            fallback_model="qwen3.5:2b",
        )
        model = _resolve_local_only_model(
            "qwen3.5:2b",
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine([]),
            all_models={"cloud": ["gpt-4"]},
        )
        assert model == "", f"Expected '', got {model!r}"


class TestResolveServerModelIntegration:
    """Integration tests for _resolve_server_model with local-only scenarios."""

    def test_local_only_selected_with_ollama_fallback(
        self,
    ) -> None:
        """'Local only' selected with config server.model = qwen3.5:2b and Ollama
        containing qwen3:4b/llama3.2:3b resolves to one of the installed Ollama models."""
        cfg = UltronConfig()
        cfg.server.model = "qwen3.5:2b"
        cfg.intelligence.default_model = "qwen3.5:2b"
        cfg.intelligence.fallback_model = "qwen3.5:2b"

        model = _resolve_server_model(
            None,
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine(["qwen3:4b"]),
            all_models={
                "multi": ["qwen3:4b"],
                "ollama": ["qwen3:4b", "llama3.2:3b"],
            },
        )
        # Should resolve to an installed Ollama model
        assert model in ("qwen3:4b", "llama3.2:3b"), f"Expected installed Ollama model, got {model!r}"

    def test_explicit_cli_model_keeps_authoritative(
        self,
    ) -> None:
        """Explicit CLI --model stays authoritative even if missing."""
        cfg = UltronConfig()
        cfg.server.model = "configured-model"
        cfg.intelligence.fallback_model = "fallback-model"

        model = _resolve_server_model(
            "explicit-model",
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine(["fallback-model"]),
            all_models={"multi": ["fallback-model"]},
        )

        assert model == "explicit-model", f"Expected explicit-model, got {model!r}"

    def test_all_engines_empty_returns_error(self) -> None:
        """When all engines are empty, _resolve_server_model returns "" and
        serve.py prints its existing informative error."""
        cfg = UltronConfig()
        cfg.server.model = "qwen3.5:2b"
        cfg.intelligence.default_model = "qwen3.5:2b"
        cfg.intelligence.fallback_model = "qwen3.5:2b"

        model = _resolve_server_model(
            None,
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine([]),
            all_models={},
        )
        assert model == "", f"Expected '', got {model!r}"

    def test_local_only_with_mixed_engines(
        self,
    ) -> None:
        """Mixed engines: cloud + vLLM + Ollama. Should prefer Ollama model over cloud."""
        cfg = UltronConfig()
        cfg.server.model = "qwen3.5:2b"
        cfg.intelligence.default_model = "qwen3.5:2b"
        cfg.intelligence.fallback_model = "qwen3.5:2b"

        model = _resolve_server_model(
            None,
            config=cfg,
            engine_name="multi",
            engine=_FakeEngine([]),
            all_models={
                "cloud": ["gpt-4", "claude-3"],
                "vllm": ["llama3.2:3b"],
                "ollama": ["qwen3:4b"],
            },
        )
        # Should prefer Ollama model
        assert model == "qwen3:4b", f"Expected qwen3:4b (Ollama), got {model!r}"