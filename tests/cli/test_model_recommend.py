"""``ultron model recommend``: an installed model first, never a download."""

import importlib
from types import SimpleNamespace

import httpx
import pytest
from click.testing import CliRunner

from ultron.core import config

m = importlib.import_module("ultron.cli.model")  # ultron.cli.model is also a command
GPU = SimpleNamespace(name="RTX", vram_gb=12.0, count=1)


def ollama(monkeypatch, models, hw_gpu=GPU, ram=16.0):
    monkeypatch.setattr(
        config, "detect_hardware", lambda: SimpleNamespace(gpu=hw_gpu, ram_gb=ram)
    )
    monkeypatch.setattr(
        config, "recommend_model", lambda hw, engine: "qwen3.5:4b" if ram else ""
    )

    def get(url, **kw):
        if models is None:
            raise httpx.ConnectError("down")
        tags = [{"name": n, "size": size * 1e9} for n, size, _ in models]
        return httpx.Response(200, json={"models": tags})

    def post(url, json, **kw):
        tools = dict((n, t) for n, _, t in models)[json["model"]]
        return httpx.Response(200, json={"capabilities": ["tools"] if tools else []})

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(httpx, "post", post)
    return CliRunner().invoke(m.model, ["recommend"]).output


def test_the_largest_installed_model_that_fits_and_calls_tools(monkeypatch):
    out = ollama(
        monkeypatch,
        [
            ("small", 3, True),
            ("good", 8, True),
            ("huge", 20, True),
            ("mute", 9, False),
            ("x:cloud", 0.0001, True),
        ],
    )
    assert "Use good (8.0 GB, already downloaded)" in out
    assert "OMNIROUTE_LOCAL_FALLBACK=good" in out


@pytest.mark.parametrize("models", [[], None])
def test_otherwise_a_download_is_only_suggested(monkeypatch, models):
    out = ollama(monkeypatch, models)
    assert "ollama pull qwen3.5:4b" in out
    assert ("not running" in out) == (models is None)


def test_too_little_memory(monkeypatch):
    out = ollama(monkeypatch, [], hw_gpu=None, ram=0)
    assert "no GPU found" in out and "use a cloud model" in out
