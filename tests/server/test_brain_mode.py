"""The Local / Cloud / Hybrid chip: which brain answers, so what leaves the PC.

The chip is a privacy statement, so each shape is asserted from the two things that
decide it — can a cloud answer, and is a local model installed — never from a string
that merely looks right in one setup.
"""

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import ultron_brain


@pytest.fixture
def app(monkeypatch):
    """A bare app with the Ultron routes, so _check() sees a same-origin request."""
    monkeypatch.setattr(ultron_brain, "_check", lambda *a, **k: None)
    monkeypatch.setattr(ultron_brain, "_load_keys", None, raising=False)
    api = FastAPI()
    api.include_router(ultron_brain.ultron_router)
    return TestClient(api)


def _setup(monkeypatch, *, omni, local, keys):
    """omni: model ids OmniRoute serves, or None when it is down. local: model names
    Ollama has, or None when it is down. keys: {env name: value} present."""

    def models(*a, **kw):
        if omni is None:
            raise httpx.ConnectError("nothing on the port")
        body = {"data": [{"id": m} for m in omni]}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    # _omniroute_models uses module-level httpx.get; local discovery goes through
    # ollama_models, which is patched directly.
    url = "http://127.0.0.1:20128/models"
    monkeypatch.setattr(ultron_brain.httpx, "get", models)
    monkeypatch.setattr(ultron_brain, "ollama_models", lambda url=None: local)
    monkeypatch.setattr(
        ultron_brain, "_uses_direct_cloud_router_for_brain", lambda: bool(keys)
    )
    if keys:
        monkeypatch.setattr(ultron_brain, "_provider_name", lambda: "Nvidia")


def test_local_only_when_nothing_cloud_answers(app, monkeypatch):
    _setup(monkeypatch, omni=None, local=["qwen3.5:2b"], keys={})
    assert app.get("/v1/ultron/brain").json() == {
        "mode": "local",
        "provider": "Ollama",
        "local_model": ultron_brain.LOCAL_MODEL,
    }


def test_hybrid_when_omniroute_and_a_local_model_both_answer(app, monkeypatch):
    _setup(monkeypatch, omni=["ultron-free"], local=["qwen3.5:2b"], keys={})
    assert app.get("/v1/ultron/brain").json()["mode"] == "hybrid"
    assert app.get("/v1/ultron/brain").json()["provider"] == "OmniRoute"


def test_cloud_without_a_local_fallback_is_not_called_hybrid(app, monkeypatch):
    """OmniRoute up, no local model: nothing falls back, so the honest word is cloud."""
    _setup(monkeypatch, omni=["ultron-free"], local=None, keys={})
    body = app.get("/v1/ultron/brain").json()
    assert body["mode"] == "cloud"
    assert body["local_model"] is None


def test_a_direct_provider_key_makes_it_cloud_even_without_omniroute(app, monkeypatch):
    _setup(monkeypatch, omni=None, local=["qwen3.5:2b"], keys={"NVIDIA_API_KEY": "k"})
    body = app.get("/v1/ultron/brain").json()
    assert body["mode"] == "cloud"
    assert body["provider"] == "Nvidia"


def test_no_brain_at_all_is_reported_rather_than_guessed(app, monkeypatch):
    _setup(monkeypatch, omni=None, local=None, keys={})
    assert app.get("/v1/ultron/brain").json()["mode"] == "none"


def test_omniroute_that_answers_garbage_counts_as_down(monkeypatch):
    """A 200 with no data array is not a cloud brain; it must not read as hybrid."""
    monkeypatch.setattr(
        ultron_brain.httpx,
        "get",
        lambda url, **kw: httpx.Response(
            200, json={}, request=httpx.Request("GET", url)
        ),
    )
    assert ultron_brain._omniroute_models() is None


def test_the_probe_never_hangs_the_hud(monkeypatch):
    """The HUD polls this: a dead port must fail fast, not hold the stats card."""
    seen = {}

    def get(url, **kw):
        seen.update(kw)
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(ultron_brain.httpx, "get", get)
    assert ultron_brain._omniroute_models() is None
    assert seen["timeout"].connect == 0.6
