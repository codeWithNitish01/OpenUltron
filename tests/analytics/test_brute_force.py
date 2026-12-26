"""Tests for the per-task-type brute-force service.

Covers :mod:`ultron.analytics.brute_force`: the 3-candidate cap, per-type
consent refusal (default model only), the confirmed=true gate, worst-case
token estimates, side-effect refusal, the hard per-run token budget, and
error-class recording.
"""

from __future__ import annotations

from ultron.analytics.brute_force import TASK_TYPES, BruteForceService
from ultron.analytics.ledger import AttemptLedger
from ultron.core.config import AttemptLedgerConfig


def _config(**kwargs) -> AttemptLedgerConfig:
    data = dict(
        default_model="default-model",
        task_models={},
        consent={},
        per_attempt_token_cap=100,
        max_total_tokens_per_run=0,
    )
    data.update(kwargs)
    return AttemptLedgerConfig(**data)


def _service(config: AttemptLedgerConfig, tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    return BruteForceService(config, ledger)


def test_task_types_are_the_four_debug_types():
    assert TASK_TYPES == ("chat", "vision", "screen_control", "monitoring")


def test_plan_without_confirmation_is_not_allowed(tmp_path):
    config = _config(task_models={"chat": ["m1", "m2"]}, consent={"chat": True})
    svc = _service(config, tmp_path)
    plan = svc.plan("chat", confirmed=False)
    assert plan.models == ["m1", "m2"]
    assert plan.worst_case_tokens == 200  # 2 candidates x 100 cap
    assert plan.allowed is False
    assert "confirmation" in plan.reason


def test_plan_without_consent_runs_default_model_only(tmp_path):
    config = _config(
        default_model="default-model",
        task_models={"chat": ["m1", "m2", "m3"]},
        consent={},  # no consent for chat
    )
    svc = _service(config, tmp_path)
    plan = svc.plan("chat", confirmed=True)
    assert plan.models == ["default-model"]
    assert plan.default_only is True
    assert plan.allowed is True

    def runner(model, state):
        assert model == "default-model"
        return {
            "prompt_tokens": 10,
            "completion_tokens": 10,
            "total_tokens": 20,
            "provider": "p",
        }

    result = svc.execute("chat", runner, confirmed=True)
    assert result.succeeded is True
    assert result.stopped_reason == "success"
    assert [a["model"] for a in result.attempts] == ["default-model"]
    assert len(result.attempts) == 1


def test_per_round_cap_is_three_models(tmp_path):
    config = _config(
        default_model="default-model",
        task_models={"chat": ["m1", "m2", "m3", "m4", "m5"]},
        consent={"chat": True},
    )
    svc = _service(config, tmp_path)
    plan = svc.plan("chat", confirmed=True)
    assert plan.models == ["m1", "m2", "m3"]
    assert plan.worst_case_tokens == 300

    # All candidates fail: every capped candidate gets exactly one attempt.
    def fail(model, state):
        raise RuntimeError("connection timed out")

    result = svc.execute("chat", fail, confirmed=True)
    assert result.stopped_reason == "exhausted"
    assert result.succeeded is False
    assert [a["model"] for a in result.attempts] == ["m1", "m2", "m3"]
    assert all(a["error_class"] == "network_error" for a in result.attempts)
    assert result.total_tokens == 0


def test_stops_at_first_success(tmp_path):
    config = _config(
        default_model="default-model",
        task_models={"chat": ["m1", "m2", "m3"]},
        consent={"chat": True},
    )
    svc = _service(config, tmp_path)

    def runner(model, state):
        if model == "m2":
            return {
                "prompt_tokens": 50,
                "completion_tokens": 50,
                "total_tokens": 100,
                "provider": "p",
            }
        raise RuntimeError("boom")

    result = svc.execute("chat", runner, confirmed=True)
    assert result.succeeded is True
    assert result.stopped_reason == "success"
    assert [a["model"] for a in result.attempts] == ["m1", "m2"]
    assert result.total_tokens == 100


def test_confirmation_required_to_start(tmp_path):
    config = _config(task_models={"chat": ["m1"]}, consent={"chat": True})
    svc = _service(config, tmp_path)
    result = svc.execute("chat", lambda m, s: {"total_tokens": 1}, confirmed=False)
    assert result.stopped_reason == "refused"
    assert result.succeeded is False
    assert result.attempts == []


def test_hard_per_run_token_budget_stops_the_round(tmp_path):
    config = _config(
        default_model="default-model",
        task_models={"chat": ["m1", "m2", "m3"]},
        consent={"chat": True},
        per_attempt_token_cap=1000,
        max_total_tokens_per_run=250,
    )
    svc = _service(config, tmp_path)

    class ExpensiveError(RuntimeError):
        def __init__(self) -> None:
            super().__init__("connection timed out")
            self.total_tokens = 400

    def expensive(model, state):
        raise ExpensiveError()

    # First attempt already crosses the 250-token cap -> round stops there.
    result = svc.execute("chat", expensive, confirmed=True)
    assert result.stopped_reason == "budget"
    assert result.succeeded is False
    assert len(result.attempts) == 1
    assert result.total_tokens == 400


def test_side_effects_refused_without_explicit_flag(tmp_path):
    config = _config(
        task_models={"screen_control": ["m1"]}, consent={"screen_control": True}
    )
    svc = _service(config, tmp_path)

    def risky(model, state):
        return {"total_tokens": 1, "provider": "p"}

    risky.side_effects = True
    result = svc.execute("screen_control", risky, confirmed=True)
    assert result.stopped_reason == "side_effects"
    assert result.attempts == []


def test_side_effects_allowed_with_explicit_flag(tmp_path):
    config = _config(
        task_models={"screen_control": ["m1"]}, consent={"screen_control": True}
    )
    svc = _service(config, tmp_path)

    def risky(model, state):
        return {"total_tokens": 1, "provider": "p"}

    risky.side_effects = True
    result = svc.execute(
        "screen_control", risky, confirmed=True, allow_side_effects=True
    )
    assert result.stopped_reason == "success"
    assert len(result.attempts) == 1


def test_unknown_task_type_rejected(tmp_path):
    svc = _service(_config(), tmp_path)
    try:
        svc.plan("telepathy")
    except ValueError as exc:
        assert "telepathy" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_error_class_mapping(tmp_path):
    config = _config(
        default_model="default-model",
        task_models={"chat": ["m1"]},
        consent={"chat": True},
    )
    svc = _service(config, tmp_path)

    class RateLimited(Exception):
        pass

    def limited(model, state):
        raise RateLimited("HTTP 429: rate limit exceeded")

    result = svc.execute("chat", limited, confirmed=True)
    assert result.attempts[0]["error_class"] == "rate_limit"
