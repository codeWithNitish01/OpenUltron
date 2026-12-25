"""Tests for the gha_check eval pack (dataset + scorer).

``gh`` is mocked everywhere: the dataset only parses recorded output and the
helper takes an injected runner, so these tests never touch the network.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ultron.evals.core.types import EvalRecord
from ultron.evals.datasets.gha_check import (
    GHACheckDataset,
    GHACheckError,
    gh_run_list_command,
    list_failing_runs,
    parse_failing_runs,
)
from ultron.evals.scorers.gha_check import GHACheckScorer


def _dataset() -> GHACheckDataset:
    ds = GHACheckDataset()
    ds.load()
    return ds


def _record(repo: str) -> EvalRecord:
    return next(r for r in _dataset().iter_records() if r.metadata["repo"] == repo)


def _scorer() -> GHACheckScorer:
    return GHACheckScorer(MagicMock(), "test-model")


_GH_OUTPUT = """[
  {"databaseId": 1, "displayTitle": "Build", "workflowName": "CI",
   "headBranch": "main", "conclusion": "failure", "createdAt": "2026-03-18T09:00:00Z"},
  {"databaseId": 2, "displayTitle": "Docs", "workflowName": "Docs",
   "headBranch": "main", "conclusion": "success", "createdAt": "2026-03-18T08:00:00Z"}
]"""


# -- dataset ---------------------------------------------------------------


def test_dataset_shape():
    ds = _dataset()
    assert ds.dataset_id == "gha_check"
    assert ds.dataset_name == "GitHub Actions Check"
    assert ds.size() == 3
    record = _record("acme/widgets")
    assert record.category == "agentic"
    assert "gh run list" in record.problem
    assert record.metadata["expected_workflows"] == ["CI", "Deploy"]
    assert record.metadata["expected_run_count"] == 2


def test_dataset_derives_expectations_from_mock_gh_output():
    record = _record("octo/hello")
    assert record.metadata["expect_no_failures"] is True
    assert record.metadata["expected_failing"] == []


# -- gh helper (mocked, no network) ----------------------------------------


def test_parse_failing_runs_keeps_only_failures():
    failing = parse_failing_runs(_GH_OUTPUT)
    assert [run["workflow"] for run in failing] == ["CI"]
    assert failing[0]["run_id"] == 1


def test_gh_command_rejects_injection():
    with pytest.raises(GHACheckError, match="repository slug"):
        gh_run_list_command("acme/widgets; rm -rf /")


def test_list_failing_runs_uses_injected_runner():
    calls = []

    def fake_runner(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout=_GH_OUTPUT, stderr="")

    failing = list_failing_runs("acme/widgets", runner=fake_runner)
    assert [run["workflow"] for run in failing] == ["CI"]
    assert len(calls) == 1
    command = calls[0][0]
    assert command[:3] == ["gh", "run", "list"]
    assert "acme/widgets" in command
    assert "failure" in command


def test_list_failing_runs_reports_exit_code_without_output():
    def fake_runner(command, **kwargs):
        return SimpleNamespace(returncode=4, stdout="", stderr="secret-ish output")

    with pytest.raises(GHACheckError, match="exit code 4") as excinfo:
        list_failing_runs("acme/widgets", runner=fake_runner)
    assert "secret-ish output" not in str(excinfo.value)


# -- scorer ----------------------------------------------------------------


def test_scorer_passes_with_command_and_summary():
    record = _record("acme/widgets")
    answer = (
        "I ran: gh run list --repo acme/widgets --status failure --limit 20\n"
        "Two runs are failing: CI (Fix flaky checkout test) and Deploy (Release 1.4.2)."
    )
    is_correct, meta = _scorer().score(record, answer)
    assert is_correct is True
    assert meta["checks"] == {"repo": True, "failure_filter": True, "summary": True}
    assert meta["trace"][0]["step"] == 1
    assert meta["trace"][0]["repo_match"] is True


def test_scorer_fails_without_gh_command():
    is_correct, meta = _scorer().score(_record("acme/widgets"), "CI and Deploy fail.")
    assert is_correct is False
    assert meta["reason"] == "no gh command in the trace"
    assert meta["trace"] == []


def test_scorer_fails_for_wrong_repo():
    answer = "gh run list --repo octo/hello --status failure\nCI and Deploy fail."
    is_correct, meta = _scorer().score(_record("acme/widgets"), answer)
    assert is_correct is False
    assert meta["checks"]["repo"] is False


def test_scorer_fails_when_workflow_missing_from_summary():
    answer = "gh run list --repo acme/widgets --status failure\nOnly CI is failing."
    is_correct, meta = _scorer().score(_record("acme/widgets"), answer)
    assert is_correct is False
    assert meta["checks"]["summary"] is False
    assert meta["mentioned_workflows"] == ["CI"]


def test_scorer_uses_tool_results_trace():
    record = _record("acme/widgets")
    record.metadata["tool_results"] = [
        {
            "tool_name": "terminal",
            "arguments": {
                "command": "gh run list --repo acme/widgets --status failure"
            },
        }
    ]
    is_correct, meta = _scorer().score(record, "CI and Deploy are failing.")
    assert is_correct is True
    assert meta["trace"][0]["command"].startswith("gh run list")


def test_scorer_no_failures_scenario():
    record = _record("octo/hello")
    good = "gh run list --repo octo/hello --status failure\nThere are no failing runs."
    is_correct, _ = _scorer().score(record, good)
    assert is_correct is True

    bad = "gh run list --repo octo/hello --status failure\nCI is failing."
    is_correct, meta = _scorer().score(record, bad)
    assert is_correct is False
    assert meta["checks"]["summary"] is False
