"""Smoke tests for `ultron self-update`.

Focus on the surface that's easy to corrupt (output formatting, exit
codes, --check short-circuit). We don't actually run pip/uv from a
unit test; the subprocess call is mocked.
"""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from ultron.cli._install_detect import InstallInfo
from ultron.cli.self_update_cmd import _modified_paths, self_update

REPO = Path("/tmp/repo with spaces")
BEFORE = "a" * 40
AFTER = "b" * 40


def _mock_info(kind: str = "pypi") -> InstallInfo:
    return InstallInfo(
        kind=kind,
        upgrade_command={
            "pypi": "pip install --upgrade openjarvis",
            "uv-tool": "uv tool upgrade openjarvis",
            "editable-git": "ultron self-update",
            "unknown": "pip install --upgrade openjarvis",
        }[kind],
        repo_root=REPO if kind == "editable-git" else None,
    )


def _fake_git(shallow="false", status="", heads=(BEFORE, AFTER), changed=()):
    """Answer the checkout's read-only git questions without a repository.

    ``heads`` is read one entry per `rev-parse HEAD`: the first call is the commit
    the checkout was on before the pull, the second what it became. ``changed``
    names the paths that differ between those two.
    """
    pending = list(heads)

    def run(repo_root, *args):
        if args[0] == "status":
            return CompletedProcess([], 0, stdout=status, stderr="")
        if args[0] == "rev-parse" and args[1] == "--is-shallow-repository":
            return CompletedProcess([], 0, stdout=shallow + "\n", stderr="")
        if args[0] == "rev-parse" and args[1] == "HEAD":
            head = pending.pop(0) if len(pending) > 1 else pending[0]
            return CompletedProcess([], 0, stdout=head + "\n", stderr="")
        if args[0] == "diff":
            return CompletedProcess([], 1 if args[-1] in changed else 0, stdout="")
        raise AssertionError(f"unexpected git call: {args}")

    return run


def test_check_flag_prints_command_and_exits_clean():
    with patch(
        "ultron.cli.self_update_cmd.detect_install",
        return_value=_mock_info("pypi"),
    ):
        result = CliRunner().invoke(self_update, ["--check"])
    assert result.exit_code == 0
    assert "pip install --upgrade openjarvis" in result.output
    assert "Install method: pypi" in result.output


@pytest.mark.parametrize("kind", ["pypi", "editable-git"])
def test_check_does_not_invoke_subprocess(kind):
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info(kind),
        ),
        patch("ultron.cli.self_update_cmd.subprocess.run") as mock_run,
    ):
        CliRunner().invoke(self_update, ["--check"])
    mock_run.assert_not_called()


def test_yes_skips_confirmation_and_runs():
    mock_proc = MagicMock(returncode=0)
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("pypi"),
        ),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=mock_proc,
        ),
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0
    assert "pip install --upgrade openjarvis" in result.output


@pytest.mark.parametrize("shallow", ["true", "false"])
def test_editable_git_repairs_history_and_rebuilds_active_venv(monkeypatch, shallow):
    """Recover tags before rebuilding even when Git has no new commits."""
    mock_proc = CompletedProcess([], 0, stdout="", stderr="")
    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    monkeypatch.setattr(
        "ultron.cli.self_update_cmd.sys.executable", "/managed venv/bin/python"
    )
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch(
            "ultron.cli.self_update_cmd._git", side_effect=_fake_git(shallow=shallow)
        ),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=mock_proc,
        ) as mock_run,
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0, result.output
    commands = [call.args[0] for call in mock_run.call_args_list]
    assert commands[0] == ["git", "fetch", "--tags"] + (
        ["--unshallow"] if shallow == "true" else []
    )
    assert commands[1] == ["git", "pull", "--ff-only"]
    assert commands[2] == [
        "uv",
        "sync",
        "--python",
        "/managed venv/bin/python",
        "--inexact",
        "--reinstall-package",
        "openjarvis",
    ]
    for call in mock_run.call_args_list:
        assert call.kwargs.get("shell") is not True
        assert call.kwargs["cwd"] == REPO
    assert mock_run.call_args.kwargs["env"]["UV_PROJECT_ENVIRONMENT"] == "/managed venv"
    assert "Start Ultron when you need it" in result.output


def test_editable_global_install_rebuilds_running_interpreter(monkeypatch):
    mock_proc = CompletedProcess([], 0, stdout="", stderr="")
    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/global python")
    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.base_prefix", "/global python")
    monkeypatch.setattr(
        "ultron.cli.self_update_cmd.sys.executable", "/global python/python"
    )
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch("ultron.cli.self_update_cmd._git", side_effect=_fake_git()),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=mock_proc,
        ) as mock_run,
    ):
        result = CliRunner().invoke(self_update, ["-y"])

    assert result.exit_code == 0
    assert mock_run.call_args.args[0] == [
        "uv",
        "pip",
        "install",
        "--python",
        "/global python/python",
        "--reinstall-package",
        "openjarvis",
        "-e",
        ".",
    ]


@pytest.mark.parametrize("failed_step", [0, 1, 2])
def test_editable_upgrade_stops_on_failure(monkeypatch, failed_step):
    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    responses = [CompletedProcess([], 0, stdout="", stderr="")] * failed_step
    responses.append(CompletedProcess([], 7, stdout="", stderr="failed"))
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch("ultron.cli.self_update_cmd._git", side_effect=_fake_git()),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run", side_effect=responses
        ) as run,
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 7
    assert run.call_count == failed_step + 1
    assert "Upgrade complete" not in result.output


def test_editable_update_refuses_a_dirty_checkout_before_stopping_the_server():
    from ultron.cli import daemon_cmd

    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch(
            "ultron.cli.self_update_cmd._git",
            side_effect=_fake_git(
                status=" M src/ultron/launcher.py\n M README.md\n M CHANGELOG.md\n"
            ),
        ),
        patch("ultron.cli.self_update_cmd.subprocess.run") as run,
        patch.object(daemon_cmd, "stop_server") as stop,
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 1
    assert "3 file(s)" in result.output
    assert "src/ultron/launcher.py" in result.output
    assert "--force" in result.output
    run.assert_not_called()
    stop.assert_not_called()


def test_editable_update_force_updates_over_local_changes(monkeypatch):
    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch(
            "ultron.cli.self_update_cmd._git",
            side_effect=_fake_git(status=" M README.md\n"),
        ),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=CompletedProcess([], 0, stdout="", stderr=""),
        ) as run,
    ):
        result = CliRunner().invoke(self_update, ["-y", "--force"])
    assert result.exit_code == 0
    assert "uncommitted changes" not in result.output
    assert ["git", "pull", "--ff-only"] in [c.args[0] for c in run.call_args_list]


def test_editable_update_stops_the_server_before_it_replaces_its_files(
    monkeypatch,
):
    """A server that keeps running keeps the modules it imported."""
    from ultron.cli import daemon_cmd

    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    stopped_at = []
    monkeypatch.setattr(
        daemon_cmd,
        "stop_server",
        lambda: (
            stopped_at.append("stop")
            or {"pid": 4321, "host": "127.0.0.1", "port": 8899}
        ),
    )
    started = []
    monkeypatch.setattr(
        daemon_cmd.start,
        "callback",
        lambda **params: started.append(params),
    )

    def run(command, **kwargs):
        stopped_at.append(command[0])
        return CompletedProcess([], 0, stdout="", stderr="")

    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch("ultron.cli.self_update_cmd._git", side_effect=_fake_git()),
        patch("ultron.cli.self_update_cmd.subprocess.run", side_effect=run),
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0
    assert stopped_at[0] == "stop"
    assert stopped_at[1] == "git"
    assert started == [
        {
            "host": "127.0.0.1",
            "port": 8899,
            "engine_key": None,
            "model_name": None,
            "agent_name": None,
        }
    ]
    assert "Stopped the running server (PID 4321)" in result.output


def test_editable_update_does_not_restart_after_a_failed_upgrade(monkeypatch):
    from ultron.cli import daemon_cmd

    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    monkeypatch.setattr(daemon_cmd, "stop_server", lambda: {"pid": 4321})
    started = []
    monkeypatch.setattr(
        daemon_cmd.start, "callback", lambda **params: started.append(params)
    )
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch("ultron.cli.self_update_cmd._git", side_effect=_fake_git()),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=CompletedProcess([], 7, stdout="", stderr=""),
        ),
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 7
    assert started == []
    assert "ultron daemon start" in result.output


def test_editable_update_leaves_a_server_that_will_not_start_as_a_warning(
    monkeypatch,
):
    """An upgrade that replaced every file must not read as failed."""
    from ultron.cli import daemon_cmd

    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    monkeypatch.setattr(daemon_cmd, "stop_server", lambda: {"pid": 4321})

    def refuse(**params):
        raise SystemExit(1)

    monkeypatch.setattr(daemon_cmd.start, "callback", refuse)
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch("ultron.cli.self_update_cmd._git", side_effect=_fake_git()),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=CompletedProcess([], 0, stdout="", stderr=""),
        ),
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0
    assert "did not start again" in result.output


def test_check_never_stops_a_running_server():
    from ultron.cli import daemon_cmd

    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch.object(daemon_cmd, "stop_server") as stop,
    ):
        CliRunner().invoke(self_update, ["--check"])
    stop.assert_not_called()


def test_modified_paths_names_only_tracked_files():
    """A checkout people run Ultron from has build output and node_modules in it."""
    status = " M src/ultron/launcher.py\nA  src/ultron/new.py\n"
    with patch(
        "ultron.cli.self_update_cmd._git",
        return_value=CompletedProcess([], 0, stdout=status, stderr=""),
    ) as git:
        paths = _modified_paths(REPO)
    assert paths == ["src/ultron/launcher.py", "src/ultron/new.py"]
    assert "--untracked-files=no" in git.call_args.args


@pytest.mark.parametrize(
    ("changed", "command"),
    [
        ("frontend/package-lock.json", ["npm", "ci", "--no-audit", "--no-fund"]),
        ("frontend/package.json", ["npm", "install", "--no-audit", "--no-fund"]),
    ],
)
def test_editable_update_installs_the_hud_when_its_dependencies_moved(
    monkeypatch, changed, command
):
    """A new HUD dependency without its install leaves the page unable to start."""
    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch(
            "ultron.cli.self_update_cmd._git",
            side_effect=_fake_git(changed=(changed,)),
        ),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=CompletedProcess([], 0, stdout="", stderr=""),
        ) as run,
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0
    npm = [c for c in run.call_args_list if c.args[0][:1] == ["npm"]]
    assert len(npm) == 1
    assert npm[0].args[0] == command
    assert npm[0].kwargs["cwd"] == REPO / "frontend"
    assert "dependencies changed" in result.output


def test_editable_update_skips_the_hud_when_nothing_moved(monkeypatch):
    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch("ultron.cli.self_update_cmd._git", side_effect=_fake_git()),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=CompletedProcess([], 0, stdout="", stderr=""),
        ) as run,
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0
    assert not [c for c in run.call_args_list if c.args[0][:1] == ["npm"]]
    assert "Start Ultron when you need it" in result.output


def test_editable_update_without_npm_says_what_to_run(monkeypatch):
    """A machine without npm is not a failed upgrade: Ultron's own code is Python."""

    def run(command, **kwargs):
        if command[:1] == ["npm"]:
            raise FileNotFoundError("npm")
        return CompletedProcess([], 0, stdout="", stderr="")

    monkeypatch.setattr("ultron.cli.self_update_cmd.sys.prefix", "/managed venv")
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("editable-git"),
        ),
        patch(
            "ultron.cli.self_update_cmd._git",
            side_effect=_fake_git(changed=("frontend/package-lock.json",)),
        ),
        patch("ultron.cli.self_update_cmd.subprocess.run", side_effect=run),
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0
    assert "npm was not found" in result.output
    assert "npm ci" in result.output


def test_failed_upgrade_propagates_exit_code():
    mock_proc = MagicMock(returncode=3)
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("pypi"),
        ),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=mock_proc,
        ),
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 3


def test_unknown_install_kind_warns_but_proceeds():
    mock_proc = MagicMock(returncode=0)
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("unknown"),
        ),
        patch(
            "ultron.cli.self_update_cmd.subprocess.run",
            return_value=mock_proc,
        ),
    ):
        result = CliRunner().invoke(self_update, ["-y"])
    assert result.exit_code == 0
    assert "Could not determine install method" in result.output


def test_decline_confirmation_exits_nonzero():
    with (
        patch(
            "ultron.cli.self_update_cmd.detect_install",
            return_value=_mock_info("pypi"),
        ),
        patch("ultron.cli.self_update_cmd.subprocess.run") as mock_run,
    ):
        result = CliRunner().invoke(self_update, input="n\n")
    assert result.exit_code == 1
    assert "Aborted" in result.output
    mock_run.assert_not_called()
