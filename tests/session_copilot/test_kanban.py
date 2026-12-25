"""Kanban check with fake commands: no real board or subprocess needed."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from ultron.session_copilot.kanban import (
    check_kanban,
    parse_kanban_output,
    resolve_kanban_command,
)

OUTPUT = """\
ID       TITLE                 STATUS
-----------------------------------
Home-92  db-sync 412 verdict  done
Home-119 mirror host down    in progress
Home-113 lftp stuck          blocked
"""


class FakeRunner:
    def __init__(self, stdout: str = OUTPUT, returncode: int = 0, stderr: str = ""):
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = stderr
        self.calls: list[list[str]] = []

    def __call__(self, argv, **_kwargs):
        self.calls.append(list(argv))
        return SimpleNamespace(
            stdout=self.stdout, stderr=self.stderr, returncode=self.returncode
        )


class TestResolveCommand:
    def test_configured_command_wins_and_is_shell_split(self):
        got = resolve_kanban_command(
            "my-board list --open", which=lambda _n: "/bin/kanban"
        )
        assert got == ["my-board", "list", "--open"]

    def test_kanban_on_path(self):
        assert resolve_kanban_command("", which=lambda _n: "/bin/kanban") == [
            "kanban",
            "list",
        ]

    def test_nothing_available(self):
        assert resolve_kanban_command("", which=lambda _n: None) is None

    def test_bad_quoting_is_unavailable(self):
        assert (
            resolve_kanban_command("kanban 'unterminated", which=lambda _n: None)
            is None
        )


class TestParse:
    def test_drops_header_separator_and_done_items(self):
        assert parse_kanban_output(OUTPUT) == [
            "Home-119 mirror host down    in progress",
            "Home-113 lftp stuck          blocked",
        ]

    def test_empty(self):
        assert parse_kanban_output("\n\n") == []


class TestCheckKanban:
    def test_configured_command_runs_and_reports_pending(self):
        runner = FakeRunner()
        report = check_kanban("my-board list", runner=runner)
        assert runner.calls == [["my-board", "list"]]
        assert report.available is True
        assert report.command == ("my-board", "list")
        assert report.pending == (
            "Home-119 mirror host down    in progress",
            "Home-113 lftp stuck          blocked",
        )
        assert report.error == ""

    def test_defaults_to_kanban_list_on_path(self):
        runner = FakeRunner()
        check_kanban("", runner=runner, which=lambda _n: "kanban")
        assert runner.calls == [["kanban", "list"]]

    def test_missing_board_is_a_noop_report(self):
        report = check_kanban("", runner=FakeRunner(), which=lambda _n: None)
        assert report.available is False
        assert report.pending == ()
        assert "not on PATH" in report.error

    def test_nonzero_exit_reports_error(self):
        report = check_kanban(
            "board list", runner=FakeRunner(stdout="", returncode=2, stderr="boom")
        )
        assert report.available is True
        assert report.error == "exit 2: boom"

    def test_oserror_is_reported_not_raised(self):
        def broken(_argv, **_kwargs):
            raise OSError("no such executable")

        report = check_kanban("board list", runner=broken)
        assert report.error.startswith("OSError")

    def test_timeout_is_reported_not_raised(self):
        def slow(_argv, **_kwargs):
            raise subprocess.TimeoutExpired(cmd="board", timeout=30)

        report = check_kanban("board list", runner=slow)
        assert report.error.startswith("TimeoutExpired")
