"""gha_check dataset — "check GitHub Actions" capability task pack.

Each task gives the agent a repository slug and asks it to list failing
workflow runs with the ``gh`` CLI and summarize them. The dataset itself
never touches the network: expected answers are derived from recorded
``gh run list --json`` output stored in each record's metadata, and the
tests inject a fake command runner.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from typing import Any, Callable, Dict, Iterable, List, Optional

from ultron.evals.core.dataset import DatasetProvider
from ultron.evals.core.types import EvalRecord

LOGGER = logging.getLogger(__name__)

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_GH_JSON_FIELDS = "databaseId,displayTitle,workflowName,headBranch,conclusion,createdAt"


class GHACheckError(RuntimeError):
    """A safe, command-output-free error from the gh CLI helper."""


def gh_run_list_command(repo: str) -> List[str]:
    """Build the failing-runs ``gh`` command for *repo* (validated slug)."""
    if not isinstance(repo, str) or not _REPO_RE.match(repo.strip()):
        raise GHACheckError("A repository slug like owner/name is required")
    return [
        "gh",
        "run",
        "list",
        "--repo",
        repo.strip(),
        "--status",
        "failure",
        "--limit",
        "20",
        "--json",
        _GH_JSON_FIELDS,
    ]


def parse_failing_runs(stdout: str) -> List[Dict[str, Any]]:
    """Parse ``gh run list --json`` output, keeping only failed runs."""
    try:
        payload = json.loads(stdout or "[]")
    except (TypeError, ValueError):
        raise GHACheckError("gh returned invalid JSON") from None
    if not isinstance(payload, list):
        raise GHACheckError("gh returned an unexpected JSON shape")

    failing: List[Dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        if str(item.get("conclusion", "")).casefold() != "failure":
            continue
        failing.append(
            {
                "run_id": item.get("databaseId"),
                "title": str(item.get("displayTitle", "")),
                "workflow": str(item.get("workflowName", "")),
                "branch": str(item.get("headBranch", "")),
                "created_at": str(item.get("createdAt", "")),
            }
        )
    return failing


def list_failing_runs(
    repo: str,
    *,
    runner: Callable[..., Any] = subprocess.run,
    timeout: float = 60.0,
) -> List[Dict[str, Any]]:
    """Run ``gh run list`` for *repo* and return its failing runs.

    *runner* is injectable so tests can mock ``gh`` without any network or
    subprocess access. Failures never include the command's raw output.
    """
    command = gh_run_list_command(repo)
    try:
        completed = runner(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise GHACheckError("gh could not be executed") from None

    if getattr(completed, "returncode", 1) != 0:
        raise GHACheckError(
            f"gh run list failed with exit code {getattr(completed, 'returncode', '?')}"
        )
    return parse_failing_runs(getattr(completed, "stdout", "") or "")


_PROMPT_TEMPLATE = """You are checking GitHub Actions health for the repository {repo}.

Use the gh CLI to list failing workflow runs, for example:

    gh run list --repo {repo} --status failure --limit 20

Then summarize the result for a teammate:
1. Which workflows are failing (name each one).
2. How many failing runs there are.
3. The most recent failure, if any.

Base the summary only on what gh returns. If there are no failing runs, say so
plainly instead of inventing failures."""

# Recorded `gh run list --json` output per scenario. Tests and the scorer use
# these exactly as if gh had printed them; nothing here is fetched live.
_SCENARIOS: List[Dict[str, Any]] = [
    {
        "repo": "acme/widgets",
        "gh_output": [
            {
                "databaseId": 4821,
                "displayTitle": "Fix flaky checkout test",
                "workflowName": "CI",
                "headBranch": "main",
                "conclusion": "failure",
                "createdAt": "2026-03-18T09:12:00Z",
            },
            {
                "databaseId": 4820,
                "displayTitle": "Release 1.4.2",
                "workflowName": "Deploy",
                "headBranch": "release/1.4",
                "conclusion": "failure",
                "createdAt": "2026-03-18T08:40:00Z",
            },
            {
                "databaseId": 4819,
                "displayTitle": "Docs build",
                "workflowName": "Docs",
                "headBranch": "main",
                "conclusion": "success",
                "createdAt": "2026-03-18T08:05:00Z",
            },
        ],
    },
    {
        "repo": "nous-research/ultron",
        "gh_output": [
            {
                "databaseId": 9107,
                "displayTitle": "Lint on pull request",
                "workflowName": "Lint",
                "headBranch": "feat/events",
                "conclusion": "failure",
                "createdAt": "2026-03-19T17:22:00Z",
            }
        ],
    },
    {
        "repo": "octo/hello",
        "gh_output": [
            {
                "databaseId": 3001,
                "displayTitle": "Build and test",
                "workflowName": "CI",
                "headBranch": "main",
                "conclusion": "success",
                "createdAt": "2026-03-20T10:00:00Z",
            }
        ],
    },
]


class GHACheckDataset(DatasetProvider):
    """Small capability pack: check failing GitHub Actions runs with gh."""

    dataset_id = "gha_check"
    dataset_name = "GitHub Actions Check"

    def __init__(self) -> None:
        self._records: List[EvalRecord] = []

    def verify_requirements(self) -> List[str]:
        return []

    def load(
        self,
        *,
        max_samples: Optional[int] = None,
        split: Optional[str] = None,
        seed: Optional[int] = None,
    ) -> None:
        scenarios = list(_SCENARIOS)
        if max_samples is not None:
            scenarios = scenarios[:max_samples]

        self._records = []
        for idx, scenario in enumerate(scenarios):
            repo = scenario["repo"]
            gh_stdout = json.dumps(scenario["gh_output"], indent=2)
            failing = parse_failing_runs(gh_stdout)
            workflows = list(dict.fromkeys(run["workflow"] for run in failing))
            self._records.append(
                EvalRecord(
                    record_id=f"gha-check-{idx:03d}",
                    problem=_PROMPT_TEMPLATE.format(repo=repo),
                    reference="; ".join(workflows) or "no failing runs",
                    category="agentic",
                    subject=repo,
                    metadata={
                        "repo": repo,
                        "gh_command": gh_run_list_command(repo),
                        "mock_gh_stdout": gh_stdout,
                        "mock_gh_returncode": 0,
                        "expected_failing": failing,
                        "expected_workflows": workflows,
                        "expected_run_count": len(failing),
                        "expect_no_failures": not failing,
                    },
                )
            )

        LOGGER.info("GitHub Actions Check: loaded %d tasks", len(self._records))

    def iter_records(self) -> Iterable[EvalRecord]:
        return iter(self._records)

    def size(self) -> int:
        return len(self._records)


__all__ = [
    "GHACheckDataset",
    "GHACheckError",
    "gh_run_list_command",
    "list_failing_runs",
    "parse_failing_runs",
]
