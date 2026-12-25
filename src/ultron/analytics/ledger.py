"""Per-attempt model-call ledger — persisted locally as JSONL.

One JSON line per model call (agent tick, brute-force candidate, ...):
attempt number within a run, provider, model, prompt/completion/total
tokens, wall time, outcome (``ok``/``failed``) plus error class.

Design mirrors :mod:`ultron.analytics`:
  * Local storage only — nothing leaves the machine.
  * Never log secrets: every stored value is screened through
    :func:`ultron.analytics.redaction.redact`; model/provider names that
    trip the PII filters are replaced with a 16-char hash.
  * Append-only, thread-safe, crash-safe writes (mkdir + flush per line).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ultron.analytics.redaction import hash_id, redact
from ultron.core.paths import get_data_dir

logger = logging.getLogger(__name__)

LEDGER_FILE_NAME = "attempt_ledger.jsonl"
MAX_MODELS_PER_TYPE = 3  # hard cap mirrored by the brute-force service

VALID_OUTCOMES = ("ok", "failed")
VALID_ERROR_CLASSES = (
    "network_error",
    "engine_unreachable",
    "model_not_found",
    "tool_timeout",
    "tool_error",
    "rate_limit",
    "auth_failure",
    "permission_denied",
    "validation_error",
    "config_error",
    "unknown_error",
)


@dataclass(slots=True)
class AttemptRecord:
    """One stored attempt; ``to_dict()`` is the JSONL line shape."""

    run_id: str
    attempt: int
    task_type: str
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    wall_time_seconds: float
    outcome: str
    attempt_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    error_class: str | None = None
    snapshot_id: str | None = None
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        # An explicit ``attempt_id=None`` (callers pass it through from an
        # optional payload field) still means "generate one".
        if not self.attempt_id:
            self.attempt_id = uuid.uuid4().hex[:12]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "attempt": self.attempt,
            "task_type": self.task_type,
            "model": self.model,
            "provider": self.provider,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "wall_time_seconds": self.wall_time_seconds,
            "outcome": self.outcome,
            "attempt_id": self.attempt_id,
            "error_class": self.error_class,
            "snapshot_id": self.snapshot_id,
            "created_at": self.created_at,
        }


def _safe_name(value: str) -> str:
    """Return a store-safe rendering of a model/provider name.

    Values that look like PII (keys, paths, tokens …) are replaced with a
    hash so the ledger never leaks secrets; empty names become "unknown".
    """
    if not value or not isinstance(value, str):
        return "unknown"
    cleaned = redact({"name": value})
    if "name" in cleaned:
        return cleaned["name"]
    return f"hash:{hash_id(value)}"


def _sanitize(record: AttemptRecord) -> dict[str, Any]:
    data = record.to_dict()
    data["model"] = _safe_name(data["model"])
    data["provider"] = _safe_name(data["provider"])
    # Second layer: drop any string value that trips the PII/length guards,
    # keep every scalar as-is (redact never mangles numbers/bools).
    return redact(data)  # type: ignore[return-value]


class AttemptLedger:
    """Append-only JSONL ledger of model attempts.

    ``path`` defaults to ``<user data dir>/attempt_ledger.jsonl``
    (:func:`ultron.core.paths.get_data_dir`, honoring ``OPENJARVIS_HOME``).
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = (
            Path(path) if path is not None else get_data_dir() / LEDGER_FILE_NAME
        )
        self._lock = threading.RLock()

    # -- writing ---------------------------------------------------------

    def append(self, record: AttemptRecord) -> None:
        """Persist one attempt. Never raises — failures are logged and swallowed."""
        line = json.dumps(_sanitize(record), sort_keys=True, separators=(",", ":"))
        with self._lock:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
            except OSError as exc:
                logger.debug("Attempt ledger append failed: %s", exc)

    # -- reading ---------------------------------------------------------

    def attempts(
        self,
        *,
        run_id: str | None = None,
        task_type: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return stored attempts (newest first), optionally filtered."""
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
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if run_id is not None and entry.get("run_id") != run_id:
                        continue
                    if task_type is not None and entry.get("task_type") != task_type:
                        continue
                    found.append(entry)
        found.sort(key=lambda e: e.get("created_at", 0))
        if limit is not None:
            found = found[-limit:]
        return found

    def runs(self) -> list[dict[str, Any]]:
        """Summarise every stored run: id, task type, attempts, tokens, outcome."""
        by_run: dict[str, dict[str, Any]] = {}
        for entry in self.attempts():
            run = by_run.setdefault(
                entry["run_id"],
                {
                    "run_id": entry["run_id"],
                    "task_type": entry.get("task_type", ""),
                    "attempts": 0,
                    "total_tokens": 0,
                    "wall_time_seconds": 0.0,
                    "ok": 0,
                    "failed": 0,
                    "first_at": entry.get("created_at"),
                    "last_at": entry.get("created_at"),
                },
            )
            run["attempts"] += 1
            run["total_tokens"] += int(entry.get("total_tokens", 0) or 0)
            run["wall_time_seconds"] += float(entry.get("wall_time_seconds", 0) or 0)
            if entry.get("outcome") == "ok":
                run["ok"] += 1
            else:
                run["failed"] += 1
            run["last_at"] = entry.get("created_at")
        return sorted(by_run.values(), key=lambda r: r["first_at"] or 0)


__all__ = [
    "AttemptLedger",
    "AttemptRecord",
    "LEDGER_FILE_NAME",
    "MAX_MODELS_PER_TYPE",
    "VALID_ERROR_CLASSES",
    "VALID_OUTCOMES",
]
