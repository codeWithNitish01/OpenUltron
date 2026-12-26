"""SQLite-backed attempt ledger: migration, indexed reads, aggregates, concurrency."""

from __future__ import annotations

import json
import sqlite3
import threading

from ultron.analytics.ledger import AttemptLedger, AttemptRecord


def _record(
    run_id: str = "run-1",
    attempt: int = 1,
    task_type: str = "chat",
    outcome: str = "ok",
    total_tokens: int = 100,
    wall_time_seconds: float = 1.5,
    created_at: float | None = None,
) -> AttemptRecord:
    kwargs = {}
    if created_at is not None:
        kwargs["created_at"] = created_at
    return AttemptRecord(
        run_id=run_id,
        attempt=attempt,
        task_type=task_type,
        model="qwen3:8b",
        provider="ollama",
        prompt_tokens=60,
        completion_tokens=total_tokens - 60,
        total_tokens=total_tokens,
        wall_time_seconds=wall_time_seconds,
        outcome=outcome,
        **kwargs,
    )


def test_jsonl_is_migrated_once_and_kept_as_migrated(tmp_path):
    jsonl = tmp_path / "attempt_ledger.jsonl"
    lines = [
        json.dumps(_record(run_id="run-1", attempt=1).to_dict()),
        "this is not json",  # corrupt line is skipped, never fatal
        "",
        json.dumps(_record(run_id="run-2", attempt=2, task_type="vision").to_dict()),
        '{"run_id": "truncated',  # corrupt line is skipped, never fatal
    ]
    jsonl.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ledger = AttemptLedger(jsonl)
    entries = ledger.attempts()
    assert [e["run_id"] for e in entries] == ["run-1", "run-2"]
    assert not jsonl.exists()
    assert (tmp_path / "attempt_ledger.jsonl.migrated").exists()

    # Re-opening must not re-import anything (even if the JSONL reappears).
    jsonl.write_text(
        json.dumps(_record(run_id="run-3").to_dict()) + "\n", encoding="utf-8"
    )
    assert len(AttemptLedger(jsonl).attempts()) == 2


def test_filters_and_limit_are_answered_by_sql(tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    for i in range(6):
        ledger.append(
            _record(
                run_id="run-1" if i % 2 else "run-2",
                attempt=i,
                task_type="chat" if i % 3 else "vision",
                created_at=1000.0 + i,
            )
        )

    # Only the SQLite database holds the data; nothing is written as JSONL.
    assert not (tmp_path / "attempt_ledger.jsonl").exists()
    assert ledger.database_path.exists()

    assert [e["attempt"] for e in ledger.attempts(run_id="run-1")] == [1, 3, 5]
    assert [e["attempt"] for e in ledger.attempts(task_type="vision")] == [0, 3]
    filtered = ledger.attempts(run_id="run-1", task_type="chat")
    assert [e["attempt"] for e in filtered] == [1, 5]

    # limit keeps the newest N, returned oldest-first like before.
    assert [e["attempt"] for e in ledger.attempts(limit=2)] == [4, 5]
    assert [e["attempt"] for e in ledger.attempts(run_id="run-1", limit=1)] == [5]
    assert ledger.attempts(limit=0) == []

    # The run_id filter is served by the composite index, not a table scan.
    with sqlite3.connect(ledger.database_path) as conn:
        plan = conn.execute(
            "EXPLAIN QUERY PLAN SELECT payload FROM attempts"
            " WHERE run_id = ? ORDER BY created_at DESC",
            ("run-1",),
        ).fetchall()
    details = " ".join(str(row[-1]) for row in plan)
    assert "idx_attempts_run_task_created" in details


def test_runs_aggregate_matches_attempts(tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    ledger.append(
        _record(
            run_id="run-1", attempt=1, outcome="ok", total_tokens=100, created_at=10.0
        )
    )
    ledger.append(
        _record(
            run_id="run-1",
            attempt=2,
            outcome="failed",
            total_tokens=50,
            wall_time_seconds=0.5,
            created_at=20.0,
        )
    )
    ledger.append(
        _record(
            run_id="run-2",
            attempt=1,
            task_type="vision",
            outcome="ok",
            total_tokens=7,
            created_at=5.0,
        )
    )

    runs = ledger.runs()
    assert [r["run_id"] for r in runs] == ["run-2", "run-1"]  # by first_at
    run1, run2 = runs[1], runs[0]
    assert run1 == {
        "run_id": "run-1",
        "task_type": "chat",
        "attempts": 2,
        "total_tokens": 150,
        "wall_time_seconds": 2.0,
        "ok": 1,
        "failed": 1,
        "first_at": 10.0,
        "last_at": 20.0,
    }
    assert run2["attempts"] == 1
    assert run2["task_type"] == "vision"


def test_corrupt_sqlite_payloads_are_skipped(tmp_path):
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    ledger.append(_record(run_id="run-1"))
    with sqlite3.connect(ledger.database_path) as conn:
        conn.execute(
            "INSERT INTO attempts (run_id, task_type, created_at, outcome,"
            " total_tokens, wall_time_seconds, payload) VALUES"
            " ('run-1', 'chat', 1.0, 'ok', 0, 0.0, '{not json')"
        )
    assert len(ledger.attempts(run_id="run-1")) == 1


def test_two_connections_write_concurrently(tmp_path):
    path = tmp_path / "attempt_ledger.jsonl"
    writers = 2
    per_writer = 25
    errors: list[BaseException] = []

    def worker(worker_id: int) -> None:
        ledger = AttemptLedger(path)  # its own SQLite connection per call
        try:
            for i in range(per_writer):
                ledger.append(_record(run_id=f"run-{worker_id}", attempt=i))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assert
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(writers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive(), "writer hung on the SQLite lock"

    assert not errors
    assert len(AttemptLedger(path).attempts()) == writers * per_writer
