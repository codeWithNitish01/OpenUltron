"""Startup model resolution in OpenUltron serve.py: a saved model that is
installed wins, a saved model without its tag is still found, and an embedding
model is never started as the model that answers."""

from __future__ import annotations

from ultron.cli.serve import _resolve_server_model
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


def _resolve(cfg: UltronConfig, engine: list[str], multi: list[str] | None = None):
    return _resolve_server_model(
        None,
        config=cfg,
        engine_name="multi",
        engine=_FakeEngine(engine),
        all_models={"multi": multi if multi is not None else engine},
    )


def test_a_saved_model_that_is_installed_is_started() -> None:
    cfg = _make_cfg("qwen3:4b", "qwen3:4b", "qwen3:4b")
    assert _resolve(cfg, ["gemma3:4b", "qwen3:4b"]) == "qwen3:4b"


def test_a_saved_model_that_is_missing_gives_way_to_one_that_can_chat() -> None:
    """qwen3.5:2b was never pulled; the embedding model must not answer for it."""
    cfg = _make_cfg("qwen3.5:2b", "qwen3.5:2b", "qwen3.5:2b")
    assert _resolve(cfg, ["nomic-embed-text:latest", "qwen3:4b"]) == "qwen3:4b"


def test_a_saved_model_without_a_tag_still_finds_itself() -> None:
    cfg = _make_cfg("gemma3", "gemma3", "gemma3")
    assert _resolve(cfg, ["gemma3:latest", "qwen3:4b"]) == "gemma3:latest"


def test_nothing_installed_keeps_the_saved_name() -> None:
    """Nothing can be listed, so the saved name is not second-guessed here."""
    cfg = _make_cfg("qwen3.5:2b", "qwen3.5:2b", "qwen3.5:2b")
    assert _resolve(cfg, [], []) == "qwen3.5:2b"


def test_an_explicit_cli_model_stays_authoritative() -> None:
    cfg = _make_cfg("configured-model", None, "fallback-model")
    model = _resolve_server_model(
        "explicit-model",
        config=cfg,
        engine_name="multi",
        engine=_FakeEngine(["fallback-model"]),
        all_models={"multi": ["fallback-model"]},
    )
    assert model == "explicit-model"
