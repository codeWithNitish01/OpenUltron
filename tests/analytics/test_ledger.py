"""Tests for the local attempt ledger (:mod:`ultron.analytics.ledger`).

Covered: write/read round trip, run summaries, filtering, and the
PII guardrail (model/provider names that look like secrets are hashed,
never stored verbatim).
"""

from __future__ import annotations

from ultron.analytics.ledger import AttemptLedger, AttemptRecord


def _record(
    run_id: str = "run-1",
    attempt: int = 1,
    task_type: str = "chat",
    model: str = "qwen3:8b",
    provider: str = "ollama",
    outcome: str = "ok",
    error_class: str | None = None,
    total_tokens: int = 100,
) -> AttemptRecord:
    return AttemptRecord(
        run_id=run_id,
        attempt=attempt,
        task_type=task_type,
        model=model,
        provider=provider,
        prompt_tokens=60,
        completion_tokens=total_tokens - 60,
        total_tokens=total_tokens,
        wall_time_seconds=1.5,
        outcome=outcome,
        error_class=error_class,
    )


def test_ledger_append_and_read(tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    rec = _record(run_id="run-1", total_tokens=100)
    ledger.append(rec)

    entries = ledger.attempts(run_id="run-1")
    assert len(entries) == 1
    entry = entries[0]
    assert entry["run_id"] == "run-1"
    assert entry["attempt"] == 1
    assert entry["task_type"] == "chat"
    assert entry["model"] == "qwen3:8b"
    assert entry["provider"] == "ollama"
    assert entry["prompt_tokens"] == 60
    assert entry["completion_tokens"] == 40
    assert entry["total_tokens"] == 100
    assert entry["wall_time_seconds"] == 1.5
    assert entry["outcome"] == "ok"
    assert entry["error_class"] is None
    assert "attempt_id" in entry and len(entry["attempt_id"]) == 12
    assert "created_at" in entry


def test_ledger_filters_by_task_type_and_run(tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    ledger.append(_record(run_id="run-1", task_type="chat"))
    ledger.append(_record(run_id="run-1", task_type="vision"))
    ledger.append(_record(run_id="run-2", task_type="chat"))

    assert len(ledger.attempts(run_id="run-1")) == 2
    assert len(ledger.attempts(task_type="chat")) == 2
    assert len(ledger.attempts(run_id="run-1", task_type="chat")) == 1
    assert ledger.attempts(run_id="missing") == []


def test_ledger_limit_respected(tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    for i in range(5):
        ledger.append(_record(run_id="run-1", attempt=i + 1))
    assert len(ledger.attempts(run_id="run-1", limit=3)) == 3


def test_ledger_run_summary(tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    ledger.append(_record(run_id="run-1", attempt=1, outcome="ok", total_tokens=100))
    ledger.append(
        _record(
            run_id="run-1",
            attempt=2,
            outcome="failed",
            error_class="network_error",
            total_tokens=50,
        )
    )

    runs = ledger.runs()
    assert len(runs) == 1
    run = runs[0]
    assert run["run_id"] == "run-1"
    assert run["attempts"] == 2
    assert run["total_tokens"] == 150
    assert run["ok"] == 1
    assert run["failed"] == 1


def test_ledger_pii_model_names_are_hashed(tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    ledger.append(_record(model="/Users/alice/.ollama/models/secret"))
    ledger.append(_record(model="sk-1234567890abcdef"))  # looks like an API key
    ledger.append(_record(model="qwen3:8b"))  # safe model name passes through

    entries = ledger.attempts()
    stored = {e["model"] for e in entries}
    assert "/Users/alice/.ollama/models/secret" not in stored
    assert "sk-1234567890abcdef" not in stored
    assert "qwen3:8b" in stored
    # Hashes are deterministic 16-char hex prefixes.
    for entry in entries:
        if entry["model"] != "qwen3:8b":
            assert entry["model"].startswith("hash:")
            assert len(entry["model"]) == 5 + 16


def test_ledger_never_breaks_on_missing_dir(tmp_path):
    ledger = AttemptLedger(tmp_path / "sub" / "attempt_ledger.jsonl")
    ledger.append(_record())
    assert len(ledger.attempts()) == 1
