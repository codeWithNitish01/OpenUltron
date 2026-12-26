"""The brain's ordered fallback chain: primary -> fallback -> local."""

from __future__ import annotations

from ultron.server import ultron_brain as b


def _chain_settings(monkeypatch, primary, fallback, local):
    monkeypatch.setattr(b, "BRAIN_MODEL", primary)
    monkeypatch.setattr(b, "BRAIN_FALLBACK_MODEL", fallback)
    monkeypatch.setattr(b, "LOCAL_MODEL", local)


def test_chain_is_primary_then_fallback_then_local(monkeypatch):
    _chain_settings(monkeypatch, "openai/gpt-x", "anthropic/claude-y", "qwen3:8b")
    assert b.brain_chain() == [
        ("primary", "openai/gpt-x"),
        ("fallback", "anthropic/claude-y"),
        ("local", "qwen3:8b"),
    ]


def test_duplicate_rungs_are_dropped(monkeypatch):
    # The default setup: primary and fallback are the same OmniRoute combo.
    _chain_settings(monkeypatch, "ultron-free", "ultron-free", "qwen3:8b")
    assert b.brain_chain() == [
        ("primary", "ultron-free"),
        ("local", "qwen3:8b"),
    ]


def test_explicit_model_argument_overrides_the_primary(monkeypatch):
    _chain_settings(monkeypatch, "openai/gpt-x", "anthropic/claude-y", "qwen3:8b")
    assert b.brain_chain("custom/model")[0] == ("primary", "custom/model")


def test_next_route_walks_the_chain_in_order(monkeypatch):
    _chain_settings(monkeypatch, "openai/gpt-x", "anthropic/claude-y", "qwen3:8b")
    assert b._next_route("openai/gpt-x") == ("fallback", "anthropic/claude-y")
    assert b._next_route("anthropic/claude-y") == ("local", "qwen3:8b")
    assert b._next_route("qwen3:8b") is None


def test_next_route_for_an_unknown_override_is_the_first_cloud_route(monkeypatch):
    _chain_settings(monkeypatch, "openai/gpt-x", "anthropic/claude-y", "qwen3:8b")
    assert b._next_route("some/other-model") == ("primary", "openai/gpt-x")


def test_next_route_for_an_unknown_override_falls_to_local_when_primary_matches(
    monkeypatch,
):
    _chain_settings(monkeypatch, "openai/gpt-x", "openai/gpt-x", "qwen3:8b")
    assert b._next_route("some/other-model") == ("primary", "openai/gpt-x")
    assert b._next_route("openai/gpt-x") == ("local", "qwen3:8b")
