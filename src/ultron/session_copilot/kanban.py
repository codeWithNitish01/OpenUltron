"""Check a kanban board when the copilot has no next action to propose.

Two sources are supported, in order:

1. a configured command (``[session_copilot].kanban_command``), shell-split;
2. the ``kanban`` CLI on ``PATH``, run as ``kanban list`` (the Hermes kanban
   tool uses this spelling).

If neither exists the check is a no-op report, not an error: a machine
without a kanban board is a normal configuration.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable

# Status words that mean an item is finished; every other line counts as pending.
_DONE_WORDS = frozenset(
    {"done", "completed", "complete", "closed", "cancelled", "canceled"}
)

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


@dataclass(frozen=True, slots=True)
class KanbanReport:
    """What one kanban check found.

    Attributes
    ----------
    available:
        False when no command was configured or found on ``PATH``.
    command:
        The argv that was (or would have been) run.
    pending:
        Non-empty output lines that do not look finished.
    error:
        Why the check could not run or failed, ``""`` on success.
    """

    available: bool
    command: tuple[str, ...] = ()
    pending: tuple[str, ...] = ()
    error: str = ""
    raw: str = field(default="", repr=False)


def resolve_kanban_command(
    configured: str = "",
    *,
    which: Callable[[str], str | None] = shutil.which,
) -> list[str] | None:
    """Configured command if set, else ``kanban list`` if on PATH, else None."""
    if configured.strip():
        try:
            parts = shlex.split(configured)
        except ValueError:
            return None
        return parts or None
    if which("kanban"):
        return ["kanban", "list"]
    return None


def _looks_done(line: str) -> bool:
    words = {word.strip("[](),:;-").lower() for word in line.split()}
    return bool(words & _DONE_WORDS)


def parse_kanban_output(text: str) -> list[str]:
    """Pending item lines from ``kanban list``-style output.

    Header and separator lines are dropped; a line naming a finished status
    (``done``, ``closed``, ...) is dropped too. Everything else is pending.
    """
    pending: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if set(line) <= set("-=+| "):
            continue
        lowered = line.lower()
        if lowered.startswith(("id ", "id\t", "# ")) and "status" in lowered:
            continue
        if _looks_done(line):
            continue
        pending.append(line)
    return pending


def check_kanban(
    command: str = "",
    *,
    runner: Runner | None = None,
    which: Callable[[str], str | None] = shutil.which,
    timeout: float = 30.0,
) -> KanbanReport:
    """Run the kanban listing once and report pending items.

    Never raises: a missing board, a broken command or a timeout all come
    back as a report with ``available``/``error`` describing what happened.
    """
    argv = resolve_kanban_command(command, which=which)
    if not argv:
        return KanbanReport(
            available=False,
            error="no kanban command configured and 'kanban' is not on PATH",
        )

    run = runner or subprocess.run
    try:
        proc = run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return KanbanReport(
            available=True,
            command=tuple(argv),
            error=f"{type(exc).__name__}: {exc}",
        )

    raw = proc.stdout or ""
    if proc.returncode != 0:
        detail = (proc.stderr or raw).strip().splitlines()
        return KanbanReport(
            available=True,
            command=tuple(argv),
            raw=raw,
            error=f"exit {proc.returncode}" + (f": {detail[0]}" if detail else ""),
        )
    return KanbanReport(
        available=True,
        command=tuple(argv),
        pending=tuple(parse_kanban_output(raw)),
        raw=raw,
    )


__all__ = [
    "KanbanReport",
    "check_kanban",
    "parse_kanban_output",
    "resolve_kanban_command",
]
