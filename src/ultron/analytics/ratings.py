"""Satisfaction ratings for model attempts — local JSONL only.

A rating attaches to one attempt (or turn): thumbs up/down, an optional
1-5 accuracy score, and tags from a closed set (``wrong``, ``slow``,
``too_many_attempts``). Ratings are joined with the attempt ledger to
produce per-model / per-provider aggregates:

  * mean accuracy rating (n shown)
  * median latency
  * attempts-to-success (mean attempt index of the first ``ok`` per run)
  * tokens per success (mean total tokens of ``ok`` attempts)

Nothing is sent anywhere; this is purely local storage.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

from ultron.analytics.ledger import AttemptLedger
from ultron.analytics.redaction import redact
from ultron.core.paths import get_data_dir

RATINGS_FILE_NAME = "ratings.jsonl"

VALID_RATINGS = ("up", "down")
VALID_TAGS = ("wrong", "slow", "too_many_attempts")
ACCURACY_MIN = 1
ACCURACY_MAX = 5

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Rating:
    attempt_id: str
    rating: str  # "up" | "down"
    accuracy: int | None = None  # 1-5 when present
    tags: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempt_id": self.attempt_id,
            "rating": self.rating,
            "accuracy": self.accuracy,
            "tags": list(self.tags),
            "created_at": self.created_at,
        }


class RatingStore:
    """Append-only JSONL store of satisfaction ratings."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = (
            Path(path) if path is not None else get_data_dir() / RATINGS_FILE_NAME
        )
        self._lock = threading.RLock()

    def append(self, rating: Rating) -> None:
        """Validate and persist one rating. Invalid ratings raise ValueError."""
        if rating.rating not in VALID_RATINGS:
            raise ValueError(
                f"invalid rating {rating.rating!r}; must be one of {VALID_RATINGS}"
            )
        if rating.accuracy is not None and not (
            isinstance(rating.accuracy, int)
            and not isinstance(rating.accuracy, bool)
            and ACCURACY_MIN <= rating.accuracy <= ACCURACY_MAX
        ):
            raise ValueError(
                f"accuracy must be an integer in [{ACCURACY_MIN}, {ACCURACY_MAX}]"
            )
        bad_tags = [tag for tag in rating.tags if tag not in VALID_TAGS]
        if bad_tags:
            raise ValueError(f"invalid tags {bad_tags}; must be subset of {VALID_TAGS}")
        if not rating.attempt_id or not isinstance(rating.attempt_id, str):
            raise ValueError("attempt_id must be a non-empty string")

        line = json.dumps(
            redact(rating.to_dict()), sort_keys=True, separators=(",", ":")
        )
        with self._lock:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
                    handle.flush()
            except OSError as exc:
                logger.debug("Rating store append failed: %s", exc)

    def ratings(self) -> list[dict[str, Any]]:
        """Return every stored rating (newest first)."""
        found: list[dict[str, Any]] = []
        with self._lock:
            if not self._path.exists():
                return []
            with self._path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        found.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        found.sort(key=lambda r: r.get("created_at", 0), reverse=True)
        return found

    # -- aggregation -----------------------------------------------------

    def aggregates(
        self,
        ledger: AttemptLedger,
        *,
        model: str | None = None,
        provider: str | None = None,
    ) -> list[dict[str, Any]]:
        """Per (provider, model) aggregates over rated attempts.

        Joins each rating to its attempt in the ledger so latency, tokens
        and outcomes are available. Returns one row per (provider, model)
        pair with ``n`` shown for every metric.
        """
        attempts_by_id: dict[str, dict[str, Any]] = {}
        for entry in ledger.attempts():
            attempts_by_id[str(entry.get("attempt_id"))] = entry

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for rating in self.ratings():
            attempt = attempts_by_id.get(rating["attempt_id"])
            if attempt is None:
                continue
            key = (str(attempt.get("provider", "")), str(attempt.get("model", "")))
            if model is not None and key[1] != model:
                continue
            if provider is not None and key[0] != provider:
                continue
            entry = {"rating": rating, "attempt": attempt}
            grouped.setdefault(key, []).append(entry)

        def _mean(values: list[float]) -> float | None:
            if not values:
                return None
            return sum(values) / len(values)

        rows: list[dict[str, Any]] = []
        for (prov, mod), entries in grouped.items():
            accuracies = [
                e["rating"]["accuracy"]
                for e in entries
                if e["rating"].get("accuracy") is not None
            ]
            latencies = [
                float(e["attempt"].get("wall_time_seconds", 0) or 0) * 1000.0
                for e in entries
            ]
            successes = [e for e in entries if e["attempt"].get("outcome") == "ok"]
            # Attempts-to-success: first ``ok`` attempt number within each run,
            # averaged across runs of this group that ever succeeded.
            first_success_by_run: dict[str, int] = {}
            for e in successes:
                run_id = e["attempt"].get("run_id")
                attempt_no = int(e["attempt"].get("attempt", 0) or 0)
                current = first_success_by_run.get(run_id)
                if current is None or attempt_no < current:
                    first_success_by_run[run_id] = attempt_no
            tokens_per_success = [
                int(e["attempt"].get("total_tokens", 0) or 0) for e in successes
            ]
            rows.append(
                {
                    "provider": prov,
                    "model": mod,
                    "n": len(entries),
                    "mean_accuracy": _mean([float(a) for a in accuracies])
                    if accuracies
                    else None,
                    "median_latency_ms": median(latencies) if latencies else None,
                    "attempts_to_success": (
                        _mean([float(v) for v in first_success_by_run.values()])
                        if first_success_by_run
                        else None
                    ),
                    "tokens_per_success": (
                        _mean([float(t) for t in tokens_per_success])
                        if tokens_per_success
                        else None
                    ),
                }
            )
        rows.sort(key=lambda r: r["n"], reverse=True)
        return rows


__all__ = [
    "Rating",
    "RatingStore",
    "RATINGS_FILE_NAME",
    "VALID_RATINGS",
    "VALID_TAGS",
]
