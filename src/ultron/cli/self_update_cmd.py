"""`ultron self-update` — upgrade Ultron to the latest release.

Runs the right upgrade command for how the user installed Ultron:

- PyPI installs get ``pip install --upgrade openjarvis``.
- uv-tool installs get ``uv tool upgrade openjarvis``.
- Editable Git checkouts recover release-tag history, fast-forward, and rebuild
  Ultron in the running environment. The inexact sync preserves packages
  previously installed through extras and dependency groups.

The detection logic is shared with the post-command "new version
available" hint in ``_version_check.py`` so both surfaces stay in sync.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

import click

import ultron
from ultron.cli._install_detect import detect_install

# Where the HUD's dependencies are declared, relative to the checkout root.
_LOCKFILE = "frontend/package-lock.json"
_MANIFEST = "frontend/package.json"


def _git(repo_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one git command in the checkout and capture what it says.

    Captured, not streamed: these calls decide what happens next, and a failing
    one should not print a page of file names the user did not ask about.
    """
    return subprocess.run(["git", *args], cwd=repo_root, capture_output=True, text=True)


def _modified_paths(repo_root: Path) -> list[str]:
    """Tracked files with uncommitted changes.

    Untracked files are left out on purpose. A checkout people run Ultron from
    has build output, a local ``.env`` and ``node_modules`` in it, and refusing
    to update over those would hit every user who ever edited a config file.
    """
    result = _git(repo_root, "status", "--porcelain", "--untracked-files=no")
    if result.returncode:
        return []
    return [line[3:] for line in result.stdout.splitlines() if line.strip()]


def _changed_between(repo_root: Path, before: str, after: str, path: str) -> bool:
    """Whether ``path`` differs between two commits of the checkout."""
    if before == after:
        return False
    # `git diff --quiet` answers with its exit code: 1 differs, 0 identical.
    result = _git(repo_root, "diff", "--quiet", f"{before}..{after}", "--", path)
    return result.returncode == 1


def _install_frontend_dependencies(repo_root: Path, lockfile_changed: bool) -> int:
    """Install the HUD's dependencies after they changed upstream.

    A new dependency in ``package.json`` without its install leaves the HUD
    unable to start, which reads as a broken update. ``npm ci`` is used when the
    lockfile moved, because it installs exactly what was tested against.

    A machine without npm is not a failed upgrade: the server, the CLI and the
    desktop app are Python. Say what to run and carry on.
    """
    frontend = repo_root / "frontend"
    command = ["npm", "ci"] if lockfile_changed else ["npm", "install"]
    command += ["--no-audit", "--no-fund"]
    click.echo("The HUD's dependencies changed; installing them...")
    try:
        return subprocess.run(command, cwd=frontend).returncode
    except OSError:
        click.echo(
            "npm was not found, so the HUD's dependencies were not installed. "
            f"Run `{' '.join(command)}` in {frontend} before starting Ultron.",
            err=True,
        )
        return 0


def _stop_running_server() -> dict:
    """Stop the server before its files are replaced, and say where it listened.

    A process that keeps running keeps the modules it imported. Replacing the
    files under it leaves a server that answers requests with code that is no
    longer on disk, so an upgrade stops it first and starts it again afterwards.
    """
    from ultron.cli.daemon_cmd import stop_server

    stopped = stop_server()
    if "pid" in stopped:
        click.echo(f"\nStopped the running server (PID {stopped['pid']}).")
    if "frontend_pid" in stopped:
        click.echo(f"Stopped the graphical frontend (PID {stopped['frontend_pid']}).")
    return stopped


def _start_after_upgrade(stopped: dict) -> None:
    """Bring the server back where it was, now running the new files."""
    if "pid" not in stopped:
        click.echo(
            "Start Ultron when you need it: the desktop app, or `ultron gui` in "
            "a terminal."
        )
        return
    # Imported here rather than at module scope: daemon_cmd is a sibling CLI
    # module, and only a successful upgrade with a server to restore needs it.
    from ultron.cli.daemon_cmd import start

    click.echo("\nStarting the server again...")
    try:
        start.callback(
            host=stopped.get("host") or None,
            port=stopped.get("port"),
            engine_key=None,
            model_name=None,
            agent_name=None,
        )
    except (OSError, SystemExit):
        # The upgrade itself worked; a server that would not come back is the
        # one thing to report, and it must not change the exit code of an update
        # that already replaced every file successfully.
        click.echo(
            "The server did not start again. Run `ultron daemon start` to see why.",
            err=True,
        )


def _checkout_problem(repo_root: Path, *, force: bool) -> str | None:
    """Why an update must not start, or None when it may.

    Separate from the update itself because it has to answer before anything is
    stopped: refusing after the server is gone leaves the user with a stopped app
    and no reason to have stopped it.
    """
    if force:
        return None
    modified = _modified_paths(repo_root)
    if not modified:
        return None
    shown = ", ".join(modified[:5])
    more = f" and {len(modified) - 5} more" if len(modified) > 5 else ""
    return (
        f"{len(modified)} file(s) in the checkout have uncommitted changes "
        f"({shown}{more}). Commit or stash them, or re-run with --force: git then "
        "keeps your edits, and refuses only where the update changes the same lines."
    )


def _update_git_checkout(repo_root: Path) -> int:
    """Repair version history and update without discarding local work."""
    shallow = _git(repo_root, "rev-parse", "--is-shallow-repository")
    if shallow.returncode:
        click.echo(shallow.stderr, err=True)
        return shallow.returncode
    if shallow.stdout.strip() not in {"true", "false"}:
        click.echo("Could not determine whether the checkout is shallow.", err=True)
        return 1

    # Fetching tags alone cannot make tags beyond a shallow boundary reachable.
    fetch = ["git", "fetch", "--tags"]
    if shallow.stdout.strip() == "true":
        fetch.append("--unshallow")
        click.echo("Restoring Git history for release version detection...")
    before = _git(repo_root, "rev-parse", "HEAD").stdout.strip()
    for command in (fetch, ["git", "pull", "--ff-only"]):
        result = subprocess.run(command, cwd=repo_root)
        if result.returncode:
            return result.returncode
    # What the pull actually brought in. Reading both commits is better than
    # trusting a file list from the output: the HUD needs its dependencies
    # installed whenever the lockfile moved, and that is a question about the
    # commits, not about what a merge commit printed.
    after = _git(repo_root, "rev-parse", "HEAD").stdout.strip()
    frontend_changed = _changed_between(repo_root, before, after, _LOCKFILE)
    manifest_changed = _changed_between(repo_root, before, after, _MANIFEST)

    # Version metadata is baked at install time, so an up-to-date checkout also
    # needs a rebuild after history repair. The Unix installer keeps its venv
    # beside src/, not inside it: target the running venv, never a new src/.venv.
    click.echo("Rebuilding Ultron in the running Python environment...")
    if sys.prefix != sys.base_prefix:
        result = subprocess.run(
            [
                "uv",
                "sync",
                "--python",
                sys.executable,
                "--inexact",
                "--reinstall-package",
                "openjarvis",
            ],
            cwd=repo_root,
            env={**os.environ, "UV_PROJECT_ENVIRONMENT": sys.prefix},
        )
    else:
        # Editable installs in a non-venv interpreter have no uv project
        # environment to sync. Reinstall into that same interpreter instead.
        result = subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                sys.executable,
                "--reinstall-package",
                "openjarvis",
                "-e",
                ".",
            ],
            cwd=repo_root,
        )
    if result.returncode:
        return result.returncode

    if frontend_changed or manifest_changed:
        code = _install_frontend_dependencies(
            repo_root, lockfile_changed=frontend_changed
        )
        if code:
            return code

    return 0


@click.command(
    "self-update",
    help=(
        "Upgrade Ultron to the latest release. Detects how you "
        "installed (pip, uv tool, editable git) and runs the right "
        "command. Use --check to only print the upgrade command "
        "without running it."
    ),
)
@click.option(
    "--check",
    is_flag=True,
    help="Print the upgrade command that would run, without executing it.",
)
@click.option(
    "--yes",
    "-y",
    is_flag=True,
    help="Skip the interactive confirmation prompt.",
)
@click.option(
    "--force",
    is_flag=True,
    help="Update even though the checkout has uncommitted changes.",
)
def self_update(check: bool, yes: bool, force: bool) -> None:
    info = detect_install()
    current = ultron.__version__

    click.echo(f"Current Ultron version: v{current}")
    click.echo(f"Install method: {info.kind}")
    if info.kind == "editable-git":
        click.echo(f"Repository: {info.repo_root}")
        click.echo(
            "Upgrade plan: restore release-tag history, git pull --ff-only, "
            "then rebuild Ultron while preserving installed extras."
        )
    else:
        click.echo(f"Upgrade command: {info.upgrade_command}")

    if check:
        return

    if info.kind == "unknown":
        click.echo(
            "\nCould not determine install method with confidence. The "
            "command above is a best guess; verify it matches how you "
            "installed before running.",
            err=True,
        )

    if not yes:
        if not click.confirm("\nRun the upgrade command now?", default=True):
            click.echo("Aborted.")
            sys.exit(1)

    if info.kind == "editable-git" and info.repo_root is not None:
        problem = _checkout_problem(info.repo_root, force=force)
        if problem:
            click.echo(problem, err=True)
            sys.exit(1)

    stopped = _stop_running_server()

    if info.kind == "editable-git":
        click.echo("\nUpdating the source checkout...\n")
    else:
        click.echo(f"\n→ {info.upgrade_command}\n")

    try:
        if info.kind == "editable-git":
            if info.repo_root is None:
                raise click.ClickException("Could not locate the editable checkout.")
            returncode = _update_git_checkout(info.repo_root)
        else:
            returncode = subprocess.run(shlex.split(info.upgrade_command)).returncode
    except OSError as exc:
        raise click.ClickException(f"Could not run the upgrade: {exc}") from exc

    if returncode != 0:
        click.echo(
            f"\nUpgrade command exited with code {returncode}. "
            "Inspect the output above for the failure mode.",
            err=True,
        )
        if "pid" in stopped:
            click.echo(
                "The server was stopped before the upgrade; start it with "
                "`ultron daemon start` once the failure above is fixed.",
                err=True,
            )
        sys.exit(returncode)

    click.echo("\nUpgrade complete. Re-run `ultron --version` to confirm.")
    _start_after_upgrade(stopped)
