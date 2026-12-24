"""The local chat and vision models are chosen from what Ollama actually has
installed, and chosen when they are used, not when the module is imported
(issue #221)."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

import httpx
import pytest

from ultron import first_run
from ultron.first_run import LocalModel, pick_local_model
from ultron.server import assistant_tools, ultron_brain

EMBED = LocalModel("nomic-embed-text:latest", 0.3, False, False)
CHAT = LocalModel("qwen3:4b", 2.5, False, True)
SEES = LocalModel("qwen2.5vl:7b", 6.0, True, True)


def test_an_embedding_model_is_never_the_one_that_answers():
    """It cannot chat: picking it made every question fail."""
    assert pick_local_model([EMBED, CHAT]) == "qwen3:4b"


def test_an_embedding_model_is_never_the_one_that_reads_the_screen():
    assert pick_local_model([EMBED, CHAT], vision=True) == ""


def test_a_vision_model_is_preferred_for_the_screen():
    assert pick_local_model([CHAT, SEES], vision=True) == "qwen2.5vl:7b"


def test_a_saved_model_is_used_when_it_is_installed():
    assert pick_local_model([CHAT, SEES], "qwen2.5vl:7b") == "qwen2.5vl:7b"


def test_a_saved_model_without_its_tag_is_found():
    """OMNIROUTE_LOCAL_FALLBACK=gemma3 with gemma3:latest installed is a match."""
    rows = [EMBED, LocalModel("gemma3:latest", 3.3, True, True)]
    assert pick_local_model(rows, "gemma3") == "gemma3:latest"


def test_a_saved_embedding_model_is_not_used_even_when_installed():
    assert pick_local_model([EMBED, CHAT], "nomic-embed-text") == "qwen3:4b"


def test_a_saved_model_that_is_installed_wins_over_the_first():
    assert pick_local_model([EMBED, SEES, CHAT], "qwen3:4b") == "qwen3:4b"


def test_names_without_capabilities_fall_back_to_their_name():
    """An older Ollama does not report capabilities; the name still tells."""
    assert pick_local_model(["nomic-embed-text", "qwen3:4b"], "") == "qwen3:4b"
    assert pick_local_model(["nomic-embed-text"], "") == ""


def test_nothing_installed_picks_nothing():
    assert pick_local_model([], "") == ""
    assert pick_local_model([], "gemma3", vision=True) == ""


class _TagsResponse:
    def __init__(self, models: list[dict[str, Any]]) -> None:
        self._models = models

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {"models": self._models}


def _install_ollama(
    monkeypatch: pytest.MonkeyPatch, models: list[dict[str, Any]]
) -> None:
    monkeypatch.setattr(first_run.httpx, "get", lambda *a, **k: _TagsResponse(models))


NOMIC_AND_QWEN = [
    {"name": "nomic-embed-text:latest", "capabilities": ["embedding"]},
    {"name": "qwen3:4b", "capabilities": ["tools", "thinking", "completion"]},
]


def test_local_model_reads_the_capabilities_ollama_reports(monkeypatch):
    _install_ollama(monkeypatch, NOMIC_AND_QWEN)
    assert first_run.local_model("http://127.0.0.1:11434") == "qwen3:4b"
    # Nothing there can read an image, so there is no vision model to name.
    assert first_run.local_model("http://127.0.0.1:11434", vision=True) == ""


def test_local_model_keeps_the_saved_name_when_ollama_is_down(monkeypatch):
    def fail(*_a, **_k):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(first_run.httpx, "get", fail)
    assert first_run.local_model("http://127.0.0.1:11434", "gemma3:4b") == "gemma3:4b"
    assert first_run.local_model("http://127.0.0.1:11434") == (
        first_run.DEFAULT_LOCAL_MODEL
    )


def test_the_brain_asks_ollama_for_the_model_when_it_answers(monkeypatch):
    monkeypatch.setenv("OMNIROUTE_LOCAL_FALLBACK", "gemma3")
    _install_ollama(
        monkeypatch, [{"name": "gemma3:latest", "capabilities": ["completion"]}]
    )
    assert ultron_brain._local_model() == "gemma3:latest"


def test_an_ollama_started_later_is_picked_up(monkeypatch):
    """The choice is made on use: a server started before Ollama still works."""
    down = {"on": True}

    def get(*_a, **_k):
        if down["on"]:
            raise httpx.ConnectError("connection refused")
        return _TagsResponse(NOMIC_AND_QWEN)

    monkeypatch.delenv("OMNIROUTE_LOCAL_FALLBACK", raising=False)
    monkeypatch.setattr(first_run.httpx, "get", get)
    assert ultron_brain._local_model() == first_run.DEFAULT_LOCAL_MODEL
    down["on"] = False
    assert ultron_brain._local_model() == "qwen3:4b"


def test_the_vision_model_is_none_when_nothing_can_see(monkeypatch):
    """The saved one cannot read images, and nothing installed can."""
    monkeypatch.setenv("ULTRON_VISION_MODEL", "qwen3:4b")
    _install_ollama(monkeypatch, NOMIC_AND_QWEN)
    assert assistant_tools.vision_model() == ""


def test_the_vision_model_keeps_a_saved_one_that_can_see(monkeypatch):
    monkeypatch.setenv("ULTRON_VISION_MODEL", "qwen2.5vl:7b")
    _install_ollama(
        monkeypatch,
        [
            {"name": "nomic-embed-text:latest", "capabilities": ["embedding"]},
            {"name": "qwen2.5vl:7b", "capabilities": ["completion", "vision"]},
        ],
    )
    assert assistant_tools.vision_model() == "qwen2.5vl:7b"


NO_OLLAMA = """
import time
t = time.monotonic()
import ultron.server.ultron_brain, ultron.server.assistant_tools  # noqa: E401,F401
print(f"{time.monotonic() - t:.3f}")
"""


def test_importing_them_does_not_wait_on_ollama():
    """Both modules used to call Ollama while they were imported."""
    # A copy of this environment, so Windows still finds its own runtime (SYSTEMROOT),
    # and PYTHONPATH still points at the checkout under test rather than an install.
    out = subprocess.run(
        [sys.executable, "-c", NO_OLLAMA],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "OLLAMA_HOST": "http://127.0.0.1:9",
            "PATH": "/usr/bin:/bin",
        },
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    assert float(out.stdout.strip()) < 2.0
