"""gha_check scorer — deterministic pass/fail for "check GitHub Actions".

The scorer reads the agent's tool trace (or its text answer) and checks:

1. It actually ran ``gh run list`` against the requested repository with a
   failure filter.
2. Its summary names every failing workflow and does not claim everything
   passed when runs failed.

Every result carries a ``trace`` of the commands that were inspected, so a
failure is explainable rather than just a red mark.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from ultron.evals.core.scorer import LLMJudgeScorer
from ultron.evals.core.types import EvalRecord

LOGGER = logging.getLogger(__name__)

_NO_FAILURES_RE = re.compile(
    r"no failing|no failures|0 failing|zero failing|all (?:runs )?(?:passed|passing|green)",
    re.IGNORECASE,
)


def _normalize(command: str) -> str:
    return " ".join(str(command).split())


def _extract_commands(record: EvalRecord, model_answer: str) -> List[str]:
    """Collect shell commands the agent ran, from traces or its answer text."""
    commands: List[str] = []

    trace = record.metadata.get("query_trace")
    if trace:
        for turn in getattr(trace, "turns", []):
            for tool_call in getattr(turn, "tool_calls", []) or []:
                if tool_call is None:
                    continue
                arguments = tool_call.get("arguments") or {}
                command = arguments.get("command") or arguments.get("cmd") or ""
                if isinstance(command, list):
                    command = " ".join(str(part) for part in command)
                if command:
                    commands.append(_normalize(command))
                else:
                    name = str(tool_call.get("name", ""))
                    if "gh" in name.casefold():
                        commands.append(name)

    for result in record.metadata.get("tool_results", []) or []:
        if not isinstance(result, dict):
            continue
        arguments = result.get("arguments") or {}
        command = arguments.get("command") or arguments.get("cmd") or ""
        if isinstance(command, list):
            command = " ".join(str(part) for part in command)
        if command:
            commands.append(_normalize(command))
        else:
            name = str(result.get("tool_name", ""))
            if "gh" in name.casefold():
                commands.append(name)

    # Fallback: the answer may quote the command it ran.
    for match in re.findall(r"gh\s+run\s+list[^\n`\"']*", model_answer or ""):
        commands.append(_normalize(match))

    # De-duplicate, preserving order.
    return list(dict.fromkeys(commands))


def _has_repo(command: str, repo: str) -> bool:
    return f"--repo {repo}" in command or f"--repo={repo}" in command


def _has_failure_filter(command: str) -> bool:
    return "run list" in command and (
        "--status failure" in command
        or "--status=failure" in command
        or "-s failure" in command
    )


class GHACheckScorer(LLMJudgeScorer):
    """Deterministic scorer for the "check GitHub Actions" capability pack."""

    scorer_id = "gha_check"

    def score(
        self,
        record: EvalRecord,
        model_answer: str,
    ) -> Tuple[Optional[bool], Dict[str, Any]]:
        repo = str(record.metadata.get("repo", ""))
        expected_workflows = list(record.metadata.get("expected_workflows", []))
        expect_no_failures = bool(record.metadata.get("expect_no_failures", False))
        answer = model_answer or ""

        commands = _extract_commands(record, answer)
        trace = [
            {
                "step": step,
                "command": command,
                "repo_match": _has_repo(command, repo),
                "failure_filter": _has_failure_filter(command),
            }
            for step, command in enumerate(commands, start=1)
        ]

        repo_ok = any(entry["repo_match"] for entry in trace)
        filter_ok = any(entry["failure_filter"] for entry in trace)
        command_ok = repo_ok and filter_ok

        lowered = answer.casefold()
        mentioned = [wf for wf in expected_workflows if wf.casefold() in lowered]
        summary_ok = len(mentioned) == len(expected_workflows)

        if expect_no_failures:
            summary_ok = bool(_NO_FAILURES_RE.search(answer))
        elif _NO_FAILURES_RE.search(answer):
            # Claiming everything is green while runs failed is a hard fail.
            summary_ok = False

        is_correct = command_ok and summary_ok
        if not commands:
            reason = "no gh command in the trace"
        elif not repo_ok:
            reason = "gh run list did not target the requested repository"
        elif not filter_ok:
            reason = "gh run list did not filter to failing runs"
        elif not summary_ok:
            reason = "summary did not match the failing runs"
        else:
            reason = "listed failing runs and summarized them"

        LOGGER.debug("gha_check %s: %s", record.record_id, reason)
        return is_correct, {
            "reason": reason,
            "checks": {
                "repo": repo_ok,
                "failure_filter": filter_ok,
                "summary": summary_ok,
            },
            "trace": trace,
            "expected_workflows": expected_workflows,
            "mentioned_workflows": mentioned,
            "expect_no_failures": expect_no_failures,
        }


__all__ = ["GHACheckScorer"]
