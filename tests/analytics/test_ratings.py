"""Tests for satisfaction ratings (:mod:`ultron.analytics.ratings`).

Covered: validation of rating/accuracy/tags, join with the attempt
ledger, and per model/provider aggregates with ``n`` shown.
"""

from __future__ import annotations

from ultron.analytics.ledger import AttemptLedger, AttemptRecord
from ultron.analytics.ratings import Rating, RatingStore


def _attempt(
    ledger: AttemptLedger,
    attempt_id: str | None = None,
    model: str = "qwen3:8b",
    provider: str = "ollama",
    outcome: str = "ok",
    latency: float = 1.0,
    total_tokens: int = 100,
) -> str:
    rec = AttemptRecord(
        run_id="run-1",
        attempt=1,
        task_type="chat",
        model=model,
        provider=provider,
        prompt_tokens=60,
        completion_tokens=40,
        total_tokens=total_tokens,
        wall_time_seconds=latency,
        outcome=outcome,
        attempt_id=attempt_id,
    )
    ledger.append(rec)
    return rec.attempt_id


def test_rating_accepts_valid_values(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    attempt_id = _attempt(ledger)

    store.append(Rating(attempt_id=attempt_id, rating="up"))
    store.append(
        Rating(attempt_id=attempt_id, rating="down", accuracy=3, tags=["slow"])
    )
    store.append(
        Rating(
            attempt_id=attempt_id,
            rating="up",
            accuracy=5,
            tags=["wrong", "too_many_attempts"],
        )
    )

    assert len(store.ratings()) == 3


def test_rating_rejects_invalid_rating(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    try:
        store.append(Rating(attempt_id="x", rating="maybe"))  # type: ignore[arg-type]
    except ValueError as exc:
        assert "rating" in str(exc)
    else:
        raise AssertionError("expected ValueError")
    assert len(store.ratings()) == 0


def test_rating_rejects_out_of_range_accuracy(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    for accuracy in (0, 6):
        try:
            store.append(Rating(attempt_id="x", rating="up", accuracy=accuracy))  # type: ignore[arg-type]
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for accuracy={accuracy}")
    assert len(store.ratings()) == 0


def test_rating_rejects_invalid_tags(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    try:
        store.append(Rating(attempt_id="x", rating="up", tags=["spam"]))
    except ValueError as exc:
        assert "tags" in str(exc)
    else:
        raise AssertionError("expected ValueError")
    assert len(store.ratings()) == 0


def test_rating_accuracy_must_be_int_not_bool(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    try:
        store.append(Rating(attempt_id="x", rating="up", accuracy=True))  # type: ignore[arg-type]
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for boolean accuracy")
    assert len(store.ratings()) == 0


def test_aggregates_join_ratings_with_attempts(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")

    aid_ok = _attempt(
        ledger, model="qwen3:8b", provider="ollama", latency=1.0, total_tokens=100
    )
    _attempt(
        ledger,
        attempt_id="unrated",
        model="qwen3:8b",
        provider="ollama",
        outcome="failed",
    )

    store.append(Rating(attempt_id=aid_ok, rating="up", accuracy=5, tags=["slow"]))

    rows = store.aggregates(ledger)
    assert len(rows) == 1
    row = rows[0]
    assert row["provider"] == "ollama"
    assert row["model"] == "qwen3:8b"
    assert row["n"] == 1
    assert row["mean_accuracy"] == 5.0
    assert row["median_latency_ms"] == 1000.0
    assert row["attempts_to_success"] == 1.0
    assert row["tokens_per_success"] == 100.0


def test_aggregates_group_by_model_and_provider(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")

    aid_a = _attempt(
        ledger, model="model-a", provider="prov-x", latency=1.0, total_tokens=100
    )
    aid_b = _attempt(
        ledger, model="model-b", provider="prov-y", latency=3.0, total_tokens=300
    )
    store.append(Rating(attempt_id=aid_a, rating="up", accuracy=4))
    store.append(Rating(attempt_id=aid_b, rating="down", accuracy=2))

    rows = store.aggregates(ledger)
    assert {(r["provider"], r["model"]) for r in rows} == {
        ("prov-x", "model-a"),
        ("prov-y", "model-b"),
    }
    assert rows[0]["n"] == 1
    assert rows[1]["n"] == 1


def test_aggregates_filter_by_model_and_provider(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")

    aid_a = _attempt(
        ledger, model="model-a", provider="prov-x", latency=1.0, total_tokens=100
    )
    aid_b = _attempt(
        ledger, model="model-b", provider="prov-x", latency=2.0, total_tokens=200
    )
    store.append(Rating(attempt_id=aid_a, rating="up", accuracy=4))
    store.append(Rating(attempt_id=aid_b, rating="up", accuracy=4))

    rows = store.aggregates(ledger, model="model-a")
    assert len(rows) == 1 and rows[0]["model"] == "model-a"

    rows = store.aggregates(ledger, provider="prov-y")
    assert rows == []


def test_aggregates_skip_unrated_and_unmatched_attempts(tmp_path):
    store = RatingStore(tmp_path / "ratings.jsonl")
    ledger = AttemptLedger(tmp_path / "attempt_ledger.jsonl")
    _attempt(ledger, model="orphan", provider="prov-x")  # no rating attached

    assert store.aggregates(ledger) == []
