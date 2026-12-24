"""Choosing the model that answers when the cloud can't.

The offline fallback was a constant, so an install that had pulled three models still
replied with whichever one the installer left behind. The choice now lives in the home
directory and is only ever set to a name Ollama reports, because a mistyped name fails
silently at the one moment the user has no other brain to ask.
"""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import ultron_brain as b


@pytest.fixture
def chosen(tmp_path, monkeypatch):
    path = tmp_path / "local_model.json"
    monkeypatch.setattr(b, "_local_model_file", lambda: path)
    monkeypatch.setattr(b, "LOCAL_MODEL", "qwen3.5:2b")
    return path


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(b, "_check", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(b.ultron_router)
    return TestClient(app)


def test_the_default_applies_until_a_model_is_chosen(chosen):
    assert not chosen.exists()
    assert b.local_model() == "qwen3.5:2b"


def test_a_chosen_model_wins_over_the_launch_default(chosen):
    chosen.write_text(json.dumps({"model": "llama3.1:8b"}), encoding="utf-8")

    assert b.local_model() == "llama3.1:8b"


@pytest.mark.parametrize(
    "content", ["", "{not json", "[]", '{"model": "  "}', '{"model": 7}']
)
def test_an_unusable_choice_file_falls_back_instead_of_raising(chosen, content):
    chosen.write_text(content, encoding="utf-8")

    assert b.local_model() == "qwen3.5:2b"


def test_the_chosen_model_is_the_one_actually_sent_to_ollama(chosen):
    chosen.write_text(json.dumps({"model": "llama3.1:8b"}), encoding="utf-8")

    payload = b._local_payload([{"role": "user", "content": "hi"}], stream=True)

    assert payload["model"] == "llama3.1:8b"


def test_the_list_route_reports_what_ollama_has_and_which_is_in_use(
    chosen, web, monkeypatch
):
    chosen.write_text(json.dumps({"model": "llama3.1:8b"}), encoding="utf-8")
    monkeypatch.setattr(b, "_ollama_models", lambda: ["llama3.1:8b", "qwen3.5:2b"])

    body = web.get("/v1/ultron/local-models").json()

    assert body == {
        "models": ["llama3.1:8b", "qwen3.5:2b"],
        "selected": "llama3.1:8b",
        "ollama": "ok",
    }


def test_a_stopped_ollama_says_so_rather_than_claiming_no_models(
    chosen, web, monkeypatch
):
    monkeypatch.setattr(b, "_ollama_models", lambda: None)

    body = web.get("/v1/ultron/local-models").json()

    assert body["ollama"] == "unreachable"
    assert body["models"] == []


def test_an_installed_model_can_be_chosen(chosen, web, monkeypatch):
    monkeypatch.setattr(b, "_ollama_models", lambda: ["llama3.1:8b", "qwen3.5:2b"])

    assert web.post("/v1/ultron/local-model", json={"model": "llama3.1:8b"}).json() == {
        "model": "llama3.1:8b"
    }
    assert json.loads(chosen.read_text(encoding="utf-8")) == {"model": "llama3.1:8b"}


def test_a_model_ollama_does_not_have_is_refused_with_the_command_to_get_it(
    chosen, web, monkeypatch
):
    monkeypatch.setattr(b, "_ollama_models", lambda: ["qwen3.5:2b"])

    r = web.post("/v1/ultron/local-model", json={"model": "llama3.1:8b"})

    assert r.status_code == 400
    assert "ollama pull llama3.1:8b" in r.json()["detail"]
    assert not chosen.exists()


def test_a_choice_cannot_be_made_while_ollama_is_down(chosen, web, monkeypatch):
    monkeypatch.setattr(b, "_ollama_models", lambda: None)

    assert (
        web.post("/v1/ultron/local-model", json={"model": "qwen3.5:2b"}).status_code
        == 503
    )
    assert not chosen.exists()


def test_an_empty_name_is_refused(chosen, web, monkeypatch):
    monkeypatch.setattr(b, "_ollama_models", lambda: ["qwen3.5:2b"])

    assert web.post("/v1/ultron/local-model", json={"model": "  "}).status_code == 400


def test_deleting_the_choice_returns_to_the_default(chosen, web):
    chosen.write_text(json.dumps({"model": "llama3.1:8b"}), encoding="utf-8")

    assert web.delete("/v1/ultron/local-model").json() == {"model": "qwen3.5:2b"}
    assert b.local_model() == "qwen3.5:2b"


def test_ollama_tags_are_sorted_and_nameless_entries_dropped(monkeypatch):
    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"models": [{"name": "z:1"}, {"size": 5}, {"name": "a:1"}]}

    monkeypatch.setattr(b.httpx, "get", lambda *a, **k: Resp())

    assert b._ollama_models() == ["a:1", "z:1"]


def test_a_dead_ollama_is_none_not_an_empty_list(monkeypatch):
    def boom(*a, **k):
        raise b.httpx.ConnectError("refused")

    monkeypatch.setattr(b.httpx, "get", boom)

    assert b._ollama_models() is None
