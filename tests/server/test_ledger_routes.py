"""Tests for the attempt-ledger server routes (:mod:`ultron.server.ledger_routes`)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.analytics.ledger import AttemptLedger, AttemptRecord
from ultron.core.config import AttemptLedgerConfig
from ultron.server import ledger_routes


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Point the default ledger/ratings paths at a per-test home.

    ``tests/conftest.py`` keeps one ``OPENJARVIS_HOME`` for the whole
    session and ``load_config`` is lru_cached, so without this the JSONL
    files (and the cached config holding their path) leak between tests
    in this module.
    """
    home = tmp_path / "openjarvis-home"
    # Patch the resolver itself rather than OPENJARVIS_HOME: the session-wide
    # autouse fixture in tests/conftest.py re-asserts that env var, and the
    # two fixtures' setup order is not guaranteed.
    monkeypatch.setattr("ultron.core.paths.get_config_dir", lambda: home)
    ledger_routes.load_config.cache_clear()
    yield home
    ledger_routes.load_config.cache_clear()


def _make_app():
    app = FastAPI()
    app.include_router(ledger_routes.router)
    app.state.attempt_ledger_task_runners = {}
    return app


def _append_attempt(
    run_id="run-1", attempt_id="attempt-1", model="qwen3:8b", task_type="chat"
):
    ledger = AttemptLedger()  # default path under the isolated OPENJARVIS_HOME
    rec = AttemptRecord(
        run_id=run_id,
        attempt=1,
        task_type=task_type,
        model=model,
        provider="ollama",
        prompt_tokens=60,
        completion_tokens=40,
        total_tokens=100,
        wall_time_seconds=1.0,
        outcome="ok",
        attempt_id=attempt_id,
    )
    ledger.append(rec)
    return rec.attempt_id


def test_list_attempts_returns_stored_entries():
    _append_attempt()
    client = TestClient(_make_app())
    resp = client.get("/v1/attempt-ledger/attempts?run_id=run-1")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert data["attempts"][0]["attempt_id"] == "attempt-1"
    assert data["attempts"][0]["model"] == "qwen3:8b"


def test_list_attempts_filters_by_task_type():
    _append_attempt(run_id="run-2", attempt_id="attempt-2", task_type="vision")
    client = TestClient(_make_app())
    resp = client.get("/v1/attempt-ledger/attempts?task_type=vision")
    assert resp.status_code == 200
    assert resp.json()["count"] == 1
    resp = client.get("/v1/attempt-ledger/attempts?task_type=chat")
    assert resp.json()["count"] == 0


def test_get_run_returns_attempts_and_summary():
    _append_attempt()
    client = TestClient(_make_app())
    resp = client.get("/v1/attempt-ledger/runs/run-1")
    assert resp.status_code == 200
    data = resp.json()
    assert data["run"]["run_id"] == "run-1"
    assert data["run"]["attempts"] == 1
    assert len(data["attempts"]) == 1


def test_get_run_unknown_is_404():
    client = TestClient(_make_app())
    resp = client.get("/v1/attempt-ledger/runs/does-not-exist")
    assert resp.status_code == 404


def test_consent_get_and_post_persists():
    app = _make_app()
    client = TestClient(app)
    resp = client.get("/v1/attempt-ledger/consent/chat")
    assert resp.status_code == 200
    assert resp.json() == {"task_type": "chat", "granted": False}

    resp = client.post("/v1/attempt-ledger/consent/chat", json={"granted": True})
    assert resp.status_code == 200
    assert resp.json() == {"task_type": "chat", "granted": True}

    # Stored consent survives a fresh service read (config.toml rewrite).
    resp = client.get("/v1/attempt-ledger/consent/chat")
    assert resp.json()["granted"] is True


def test_consent_unknown_task_type_is_400():
    client = TestClient(_make_app())
    resp = client.post("/v1/attempt-ledger/consent/telepathy", json={"granted": True})
    assert resp.status_code == 400


def test_brute_force_plan_shows_estimate():
    client = TestClient(_make_app())
    resp = client.post(
        "/v1/attempt-ledger/brute-force/plan", json={"task_type": "chat"}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["allowed"] is False  # confirmation not yet given
    assert data["worst_case_tokens"] >= 0
    assert (
        data["reason"]
        == "confirmation required (set confirmed=true) before the round starts"
    )


def test_brute_force_run_without_confirmation_is_refused():
    client = TestClient(_make_app())
    resp = client.post(
        "/v1/attempt-ledger/brute-force/run",
        json={"task_type": "chat", "confirmed": False},
    )
    assert resp.status_code == 200
    assert resp.json()["stopped_reason"] == "refused"


def test_brute_force_run_executes_registered_task_runner(_isolated_home):
    app = _make_app()
    # A round needs a model to run: seed the default model explicitly
    # instead of relying on whatever the developer's config.toml holds.
    app.state.config = SimpleNamespace(
        attempt_ledger=AttemptLedgerConfig(
            default_model="test-model",
            path=str(_isolated_home / "attempt_ledger.jsonl"),
        )
    )

    def runner(model, state):
        assert model == "test-model"
        return {
            "prompt_tokens": 10,
            "completion_tokens": 10,
            "total_tokens": 20,
            "provider": "p",
        }

    app.state.attempt_ledger_task_runners["chat"] = runner
    client = TestClient(app)
    resp = client.post(
        "/v1/attempt-ledger/brute-force/run",
        json={"task_type": "chat", "confirmed": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["succeeded"] is True
    assert data["stopped_reason"] == "success"
    assert data["attempts"] == 1


def test_brute_force_run_without_runner_is_501():
    client = TestClient(_make_app())
    resp = client.post(
        "/v1/attempt-ledger/brute-force/run",
        json={"task_type": "chat", "confirmed": True},
    )
    assert resp.status_code == 501


def test_rating_post_roundtrip_and_validation():
    attempt_id = _append_attempt(attempt_id="rating-attempt")
    client = TestClient(_make_app())

    resp = client.post(
        "/v1/attempt-ledger/ratings",
        json={
            "attempt_id": attempt_id,
            "rating": "up",
            "accuracy": 5,
            "tags": ["slow"],
        },
    )
    assert resp.status_code == 201
    assert resp.json() == {"accepted": True}

    for bad in (
        {"attempt_id": attempt_id, "rating": "maybe"},
        {"attempt_id": attempt_id, "rating": "up", "accuracy": 9},
        {"attempt_id": attempt_id, "rating": "up", "tags": ["spam"]},
    ):
        resp = client.post("/v1/attempt-ledger/ratings", json=bad)
        assert resp.status_code == 400, bad


def test_rating_aggregates_require_a_match():
    attempt_id = _append_attempt(attempt_id="agg-attempt")
    client = TestClient(_make_app())
    client.post(
        "/v1/attempt-ledger/ratings",
        json={"attempt_id": attempt_id, "rating": "up", "accuracy": 4},
    )
    resp = client.get("/v1/attempt-ledger/ratings/aggregates")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert data["rows"][0]["n"] == 1
    assert data["rows"][0]["mean_accuracy"] == 4.0

    resp = client.get("/v1/attempt-ledger/ratings/aggregates?model=nonexistent")
    assert resp.json()["count"] == 0
