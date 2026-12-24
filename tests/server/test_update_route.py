"""The HUD's System card asks whether a release is out; it must never install one."""

from __future__ import annotations

import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import update_routes


@pytest.fixture(autouse=True)
def _fresh_answer(monkeypatch):
    monkeypatch.setattr(update_routes, "_answer", {})
    monkeypatch.setattr(update_routes, "_answered_at", 0.0)


def _get(monkeypatch, state):
    from ultron.cli import _version_check

    asked = []

    def answer():
        asked.append(True)
        return state() if callable(state) else state

    monkeypatch.setattr(_version_check, "update_state", answer)
    app = FastAPI()
    app.include_router(update_routes.create_update_router())
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    return client.get("/v1/ultron/update"), asked


def test_a_newer_release_is_reported_with_its_command(monkeypatch):
    response, _ = _get(
        monkeypatch,
        {
            "current": "1.1.0",
            "latest": "1.2.0",
            "available": True,
            "command": "ultron self-update",
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "current": "1.1.0",
        "latest": "1.2.0",
        "available": True,
        "command": "ultron self-update",
    }


def test_being_current_is_an_answer_too(monkeypatch):
    response, _ = _get(
        monkeypatch,
        {"current": "1.2.0", "latest": "1.2.0", "available": False, "command": ""},
    )
    assert response.json()["available"] is False


def test_the_answer_is_held_for_a_minute(monkeypatch):
    """The HUD polls every ten minutes; a reload must not become a GitHub call."""
    _, asked = _get(
        monkeypatch,
        {"current": "1.0.0", "latest": "1.1.0", "available": True, "command": "x"},
    )
    assert update_routes.update_state()["latest"] == "1.1.0"
    assert len(asked) == 1


def test_it_asks_again_after_the_minute(monkeypatch):
    _get(monkeypatch, {"current": "1.0.0", "latest": "1.1.0", "available": True})
    monkeypatch.setattr(update_routes, "_answered_at", time.time() - 61)
    assert update_routes.update_state()["latest"] == "1.1.0"


def test_a_broken_check_is_an_empty_answer_not_a_failure(monkeypatch):
    def boom():
        raise RuntimeError("no network")

    response, _ = _get(monkeypatch, boom)
    assert response.status_code == 200
    assert response.json() == {}


def test_an_opted_out_user_still_gets_an_answer(monkeypatch):
    """The CLI reports ``available: false`` when it will not poll; pass it through."""
    response, _ = _get(
        monkeypatch,
        {"current": "1.1.0", "latest": None, "available": False, "command": ""},
    )
    assert response.status_code == 200
    assert response.json()["available"] is False


def test_the_route_asks_for_the_brain_guard(monkeypatch):
    """A foreign Origin must be refused before any release is reported."""
    from ultron.server import ultron_brain

    def refuse(_request, json_body=False):
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail="Origin not allowed")

    monkeypatch.setattr(ultron_brain, "_check", refuse)
    app = FastAPI()
    app.include_router(update_routes.create_update_router())
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    assert client.get("/v1/ultron/update").status_code == 403
