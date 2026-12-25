"""Per-task-type brute-force execution with consent, confirmation and budget guards.

First-run debugging aid: for a given task type (chat, vision, screen
control, monitoring) try up to 3 candidate models in one round, each
against a fresh conversation state and the same initial workspace
snapshot, until one attempt succeeds or the round's budget is exhausted.

Guards:
  * per-task-type model list setting (``attempt_ledger.task_models``),
    hard-capped at 3 candidates per type per round;
  * stored per-task-type consent — no consent means the default model
    only, no brute force;
  * worst-case token estimate (candidates x per-attempt cap) computed
    before anything runs; execution requires ``confirmed=true``;
  * hard per-run token cap — the round stops as soon as cumulative
    tokens reach it;
  * isolation — fresh conversation state per attempt, same snapshot id
    across the round, and tasks with side effects only run when the
    caller passes ``allow_side_effects=true``.

Every attempt is recorded in the local attempt ledger.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from ultron.analytics.ledger import (
    MAX_MODELS_PER_TYPE,
    AttemptLedger,
    AttemptRecord,
)
from ultron.core.config import AttemptLedgerConfig

# The four task types the UI offers for first-run debugging.
TASK_TYPES: tuple[str, ...] = ("chat", "vision", "screen_control", "monitoring")

TaskRunner = Callable[[str, dict[str, Any]], dict[str, Any]]
"""``task_fn(model, state)`` -> ``{"prompt_tokens", "completion_tokens",
"total_tokens", "provider"?}``. Raises when the attempt fails. Set
``task_fn.side_effects = True`` for tasks that mutate state outside the
isolated snapshot (screen control, …); they are refused unless the
caller passes ``allow_side_effects=true``."""


@dataclass(slots=True)
class RunPlan:
    task_type: str
    models: list[str]  # candidates for this round (capped at 3)
    default_only: bool  # True when no consent -> default model only
    worst_case_tokens: int  # len(models) x per-attempt cap
    confirmed: bool  # caller acknowledged the estimate
    allowed: bool  # True only when confirmation was given
    reason: str = ""  # why the round is not allowed, if any


@dataclass(slots=True)
class RunResult:
    run_id: str
    task_type: str
    attempts: list[dict[str, Any]]  # stored ledger entries, in order
    succeeded: bool
    stopped_reason: (
        str  # "success" | "budget" | "exhausted" | "refused" | "side_effects"
    )
    total_tokens: int
    wall_time_seconds: float


def _error_class(exc: BaseException) -> str:
    """Map a caught exception to one of the ledger's error classes."""
    msg = str(exc).lower()
    if any(p in msg for p in ("429", "rate limit", "too many requests")):
        return "rate_limit"
    if any(
        p in msg for p in ("401", "unauthorized", "invalid api key", "invalid_api_key")
    ):
        return "auth_failure"
    if any(p in msg for p in ("403", "forbidden", "permission", "access denied")):
        return "permission_denied"
    if any(
        p in msg for p in ("404", "not found", "model_not_found", "model not found")
    ):
        return "model_not_found"
    if any(
        p in msg
        for p in ("timeout", "timed out", "connection", "unavailable", "502", "503")
    ):
        return "network_error"
    if "context length" in msg or "context_window" in msg:
        return "validation_error"
    return "unknown_error"


class BruteForceService:
    def __init__(
        self,
        config: AttemptLedgerConfig,
        ledger: AttemptLedger | None = None,
    ) -> None:
        self.config = config
        self.ledger = ledger or AttemptLedger(config.path or None)
        self._lock = threading.RLock()

    # -- configuration ---------------------------------------------------

    def has_consent(self, task_type: str) -> bool:
        return bool(self.config.consent.get(task_type))

    def candidate_models(self, task_type: str) -> list[str]:
        """Configured candidates for the type, hard-capped at 3."""
        models = list(self.config.task_models.get(task_type, []))
        seen: list[str] = []
        for model in models:
            if model and model not in seen:
                seen.append(model)
        return seen[:MAX_MODELS_PER_TYPE]

    # -- planning --------------------------------------------------------

    def plan(self, task_type: str, *, confirmed: bool = False) -> RunPlan:
        if task_type not in TASK_TYPES:
            raise ValueError(
                f"unknown task type {task_type!r}; expected one of {TASK_TYPES}"
            )

        if self.has_consent(task_type):
            models = self.candidate_models(task_type)
            if not models and self.config.default_model:
                models = [self.config.default_model]
            default_only = len(models) <= 1
        else:
            # No consent for this task type: default model only.
            models = [self.config.default_model] if self.config.default_model else []
            default_only = True

        worst_case = len(models) * self.config.per_attempt_token_cap
        allowed = bool(confirmed) and bool(models)
        reason = ""
        if not confirmed:
            # Confirmation is required regardless of what is configured: the
            # caller must acknowledge the worst-case estimate first.
            reason = (
                "confirmation required (set confirmed=true) before the round starts"
            )
        elif not models:
            reason = "no model available for this task type"
            allowed = False
        return RunPlan(
            task_type=task_type,
            models=models,
            default_only=default_only,
            worst_case_tokens=worst_case,
            confirmed=confirmed,
            allowed=allowed,
            reason=reason,
        )

    # -- execution -------------------------------------------------------

    def execute(
        self,
        task_type: str,
        task_fn: TaskRunner,
        *,
        confirmed: bool = False,
        allow_side_effects: bool = False,
        run_id: str | None = None,
    ) -> RunResult:
        if task_type not in TASK_TYPES:
            raise ValueError(
                f"unknown task type {task_type!r}; expected one of {TASK_TYPES}"
            )

        if getattr(task_fn, "side_effects", False) and not allow_side_effects:
            return RunResult(
                run_id=run_id or uuid.uuid4().hex,
                task_type=task_type,
                attempts=[],
                succeeded=False,
                stopped_reason="side_effects",
                total_tokens=0,
                wall_time_seconds=0.0,
            )

        plan = self.plan(task_type, confirmed=confirmed)
        if not plan.allowed:
            return RunResult(
                run_id=run_id or uuid.uuid4().hex,
                task_type=task_type,
                attempts=[],
                succeeded=False,
                stopped_reason="refused",
                total_tokens=0,
                wall_time_seconds=0.0,
            )

        run_id = run_id or uuid.uuid4().hex
        # Same initial workspace snapshot for every attempt in the round.
        snapshot_id = run_id
        cumulative_tokens = 0
        wall_total = 0.0
        attempts: list[dict[str, Any]] = []
        succeeded = False
        stopped_reason = "exhausted"

        for index, model in enumerate(plan.models, start=1):
            # Fresh conversation state per attempt; snapshot shared across the round.
            state = {
                "run_id": run_id,
                "snapshot_id": snapshot_id,
                "attempt": index,
                "task_type": task_type,
                "messages": [],
            }
            start = time.time()
            outcome = "failed"
            error_class: str | None = None
            prompt_tokens = 0
            completion_tokens = 0
            total_tokens = 0
            provider = "unknown"
            try:
                output = task_fn(model, state) or {}
                prompt_tokens = int(output.get("prompt_tokens", 0) or 0)
                completion_tokens = int(output.get("completion_tokens", 0) or 0)
                total_tokens = int(output.get("total_tokens", 0) or 0)
                provider = str(output.get("provider") or "unknown")
                outcome = "ok"
            except Exception as exc:
                total_tokens = int(getattr(exc, "total_tokens", 0) or 0)
                error_class = _error_class(exc)
            finally:
                wall = time.time() - start
                wall_total += wall
                record = AttemptRecord(
                    run_id=run_id,
                    attempt=index,
                    task_type=task_type,
                    model=model,
                    provider=provider,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    wall_time_seconds=wall,
                    outcome=outcome,
                    error_class=error_class,
                    snapshot_id=snapshot_id,
                )
                self.ledger.append(record)
                attempts.append(record.to_dict())
                cumulative_tokens += total_tokens

            if outcome == "ok":
                stopped_reason = "success"
                succeeded = True
                break
            if (
                self.config.max_total_tokens_per_run > 0
                and cumulative_tokens >= self.config.max_total_tokens_per_run
            ):
                stopped_reason = "budget"
                break

        return RunResult(
            run_id=run_id,
            task_type=task_type,
            attempts=attempts,
            succeeded=succeeded,
            stopped_reason=stopped_reason,
            total_tokens=cumulative_tokens,
            wall_time_seconds=wall_total,
        )


__all__ = [
    "BruteForceService",
    "RunPlan",
    "RunResult",
    "TASK_TYPES",
    "TaskRunner",
]
