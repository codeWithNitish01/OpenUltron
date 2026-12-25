"""Failure advisor: turn a failed agent step into advice for the next attempt.

Same shape as ``ultron.agents.hybrid.advisors`` (advisor models, arXiv:2510.02453):
an advisor model reads what the executor did and writes feedback that steers the
next attempt. Here the advisor reviews a *failure* instead of a draft answer: it
gets a compact packet (the task, the last few tool calls with truncated outputs,
the error and a few environment facts) and returns two or three concrete
alternative approaches. The executor appends that advice to the retry.

The advisor is **tool-less and read-only**: its only capability is
``complete(prompt, model, max_tokens) -> str``. It never runs a tool, touches a
file or the network on its own; it only writes text.

Settings
--------
* ``DEFAULT_ENABLED`` is True. Turn it off with ``ULTRON_FAILURE_ADVISOR=0`` (an
  operator kill switch that always wins) or ``failure_advisor.enabled: false``
  in the agent config.
* Attempts are capped at ``DEFAULT_MAX_ATTEMPTS`` (3) per tick, and the advisor's
  output is capped in tokens (``DEFAULT_ADVISOR_MAX_TOKENS``) and characters.
* Every call is recorded as an :class:`AdviceAttempt` (attempt number, advisor
  model, advice, outcome) so the UI or a trace can show what was tried later.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

logger = logging.getLogger(__name__)

DEFAULT_ENABLED = True
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_ADVISOR_MAX_TOKENS = 512
DEFAULT_MAX_TOOL_CALLS = 5
DEFAULT_OUTPUT_CHARS = 500
DEFAULT_ERROR_CHARS = 1000
DEFAULT_TASK_CHARS = 4000
DEFAULT_MAX_ADVICE_CHARS = 2000
ENV_SWITCH = "ULTRON_FAILURE_ADVISOR"

# Prompt shape copied from AdvisorsAgent's ADVISOR_TEMPLATE: an advisor, not an
# answerer. It asks for 2-3 concrete alternatives instead of a complete solution.
ADVISOR_FAILURE_TEMPLATE = """You are an expert advisor reviewing another agent's failed attempt at a task. Your job is NOT to do the task yourself; it is to give the agent concrete, actionable feedback so its next attempt succeeds.

The task was:
{task}

The last tool calls were (oldest first; outputs truncated):
{tool_calls}

The error that ended the attempt was:
{error}

Relevant environment facts:
{environment}

Provide feedback focused on:
1. The most likely cause of the failure.
2. Two or three concrete alternative approaches the agent should try next (name the tool or the step to change).
3. What it should verify before retrying.

Be concise (a short paragraph or a few bullet points). Do NOT restate the task. Do NOT attempt the task yourself."""

# (prompt, model, max_tokens) -> advisor text. The only capability the advisor gets.
CompleteFn = Callable[[str, str, int], str]


def advisor_enabled(config: dict[str, Any] | None = None) -> bool:
    """Whether the failure advisor runs for this agent.

    The env switch is an operator kill switch and always wins when it says off;
    otherwise an explicit ``failure_advisor.enabled`` in the agent config wins,
    and the default is on.
    """
    env = os.environ.get(ENV_SWITCH, "").strip().lower()
    if env in {"0", "false", "off", "no"}:
        return False
    cfg = (config or {}).get("failure_advisor") or {}
    if "enabled" in cfg:
        return bool(cfg["enabled"])
    if env in {"1", "true", "on", "yes"}:
        return True
    return DEFAULT_ENABLED


def _truncate(text: Any, limit: int) -> str:
    value = "" if text is None else str(text)
    if limit <= 0:
        return ""
    return value if len(value) <= limit else value[: max(limit - 3, 0)] + "..."


def build_failure_packet(
    task: str,
    tool_calls: Iterable[dict[str, Any]] | None,
    error: Any,
    environment: dict[str, Any] | None = None,
    *,
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    output_chars: int = DEFAULT_OUTPUT_CHARS,
    error_chars: int = DEFAULT_ERROR_CHARS,
) -> dict[str, Any]:
    """Build the compact packet the advisor reads.

    Only the last ``max_tool_calls`` calls survive and every output is truncated,
    so a long agent run cannot blow the advisor's context. ``tool_calls`` entries
    may use either the trace shape (``tool``/``args``/``output``) or the manager
    shape (``tool``/``arguments``/``result``/``success``).
    """
    calls: list[dict[str, Any]] = []
    for call in list(tool_calls or [])[-max_tool_calls:]:
        calls.append(
            {
                "tool": str(call.get("tool", "")),
                "arguments": _truncate(
                    call.get("arguments", call.get("args", "")), output_chars
                ),
                "success": bool(call.get("success", "output" in call)),
                "output": _truncate(
                    call.get("output", call.get("result", "")), output_chars
                ),
            }
        )
    return {
        "task": _truncate(task, DEFAULT_TASK_CHARS),
        "tool_calls": calls,
        "error": _truncate(error, error_chars),
        "environment": {
            str(key): _truncate(value, 300)
            for key, value in (environment or {}).items()
        },
    }


def format_failure_packet(packet: dict[str, Any]) -> str:
    """Render a packet with the advisor template."""
    calls = packet.get("tool_calls") or []
    if calls:
        tool_text = "\n".join(
            f"- {call['tool']}({call['arguments']}) -> "
            f"{'ok' if call['success'] else 'failed'}: {call['output']}"
            for call in calls
        )
    else:
        tool_text = "(no tool calls recorded)"
    environment = packet.get("environment") or {}
    env_text = "\n".join(f"- {key}: {value}" for key, value in environment.items())
    return ADVISOR_FAILURE_TEMPLATE.format(
        task=packet.get("task", ""),
        tool_calls=tool_text,
        error=packet.get("error", ""),
        environment=env_text or "(none)",
    )


def _provider_of(model: str) -> str:
    """Provider part of a model id.

    ``openai/gpt-x`` -> ``openai``, ``qwen3:8b`` -> ``qwen3``.
    """
    for separator in ("/", ":"):
        if separator in model:
            return model.split(separator, 1)[0]
    return model


def pick_advisor_model(
    failed_model: str,
    candidates: Sequence[str],
    attempt: int = 1,
) -> str | None:
    """Pick an advisor model that differs from the one that failed, when possible.

    Preference order: a different provider first (an outage or a rate limit on one
    provider usually doesn't hit another), then a different model on the same
    provider. Returns None when every candidate is the failed model itself.
    """
    unique: list[str] = []
    for candidate in candidates or []:
        if candidate and candidate not in unique:
            unique.append(candidate)
    if not unique:
        return None
    failed_provider = _provider_of(failed_model) if failed_model else ""
    ordered = [c for c in unique if _provider_of(c) != failed_provider]
    ordered += [
        c for c in unique if _provider_of(c) == failed_provider and c != failed_model
    ]
    if not ordered:
        return None
    return ordered[min(max(attempt - 1, 0), len(ordered) - 1)]


@dataclass
class AdviceAttempt:
    """One advisor call, kept so it can be shown later."""

    attempt: int
    advisor_model: str
    advice: str
    outcome: str  # "advised" | "advisor_error"

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempt": self.attempt,
            "advisor_model": self.advisor_model,
            "advice": self.advice,
            "outcome": self.outcome,
        }


class FailureAdvisor:
    """Tool-less, read-only advisor for failed agent steps.

    ``complete`` is the only capability it is given: no tools, no file or network
    access of its own. Each call is recorded as an :class:`AdviceAttempt`; at most
    ``max_attempts`` calls are made.
    """

    def __init__(
        self,
        complete: CompleteFn | None = None,
        models: Sequence[str] | None = None,
        *,
        failed_model: str = "",
        enabled: bool = DEFAULT_ENABLED,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        advisor_max_tokens: int = DEFAULT_ADVISOR_MAX_TOKENS,
        max_advice_chars: int = DEFAULT_MAX_ADVICE_CHARS,
    ) -> None:
        self._complete = complete
        self._models = list(models or [])
        self._failed_model = failed_model
        self.enabled = enabled
        self.max_attempts = max(0, int(max_attempts))
        self.advisor_max_tokens = max(0, int(advisor_max_tokens))
        self.max_advice_chars = max(0, int(max_advice_chars))
        self._attempts: list[AdviceAttempt] = []

    @property
    def attempts(self) -> list[AdviceAttempt]:
        return list(self._attempts)

    def records(self) -> list[dict[str, Any]]:
        return [attempt.to_dict() for attempt in self._attempts]

    def can_advise(self) -> bool:
        return (
            self.enabled
            and self._complete is not None
            and len(self._attempts) < self.max_attempts
        )

    def advisor_model(self, attempt: int | None = None) -> str:
        """Model for the next attempt: different provider/model when available."""
        attempt = attempt or len(self._attempts) + 1
        picked = pick_advisor_model(self._failed_model, self._models, attempt)
        return picked or self._failed_model

    def advise(self, packet: dict[str, Any]) -> AdviceAttempt | None:
        """Ask the advisor about one failure; None when disabled or capped."""
        if not self.can_advise():
            return None
        attempt = len(self._attempts) + 1
        model = self.advisor_model(attempt)
        prompt = format_failure_packet(packet)
        try:
            advice = (
                self._complete(prompt, model, self.advisor_max_tokens) or ""
            ).strip()
            outcome = "advised"
        except Exception as exc:  # advising must never break the retry itself
            logger.warning("Failure advisor call failed (attempt %d): %s", attempt, exc)
            advice = f"advisor error: {exc}"
            outcome = "advisor_error"
        record = AdviceAttempt(
            attempt=attempt,
            advisor_model=model,
            advice=advice[: self.max_advice_chars],
            outcome=outcome,
        )
        self._attempts.append(record)
        return record


__all__ = [
    "ADVISOR_FAILURE_TEMPLATE",
    "AdviceAttempt",
    "DEFAULT_ADVISOR_MAX_TOKENS",
    "DEFAULT_ENABLED",
    "DEFAULT_MAX_ATTEMPTS",
    "ENV_SWITCH",
    "FailureAdvisor",
    "advisor_enabled",
    "build_failure_packet",
    "format_failure_packet",
    "pick_advisor_model",
]
