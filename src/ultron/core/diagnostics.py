"""One text block that describes this installation well enough to act on it.

A user reporting "it doesn't work" has the facts scattered across four log files in a
directory they were never told about, a version number they can't see, and a config they
shouldn't paste. This gathers the part of that a maintainer actually needs into one
plain-text block, redacted, so it can be pasted into an issue without reading it first.

Deliberately not a ``doctor`` run: doctor probes engines over the network and takes a
minute. Everything here is local and finishes immediately, because it is offered behind
a button in the HUD as well as on the command line.
"""

from __future__ import annotations

import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from ultron.core import paths
from ultron.security.credential_stripper import CredentialStripper

# Logs worth including, most useful first. desktop-services.log holds the output of the
# server and OmniRoute child processes, which is where a failed start actually says why.
LOG_NAMES = (
    "desktop.log",
    "server.log",
    "desktop-services.log",
    "cli.log",
)

DEFAULT_LINES = 60
_stripper = CredentialStripper()


def _stamp(path: Path) -> str:
    """Size and modification time, or ``missing`` — never a traceback."""
    try:
        stat = path.stat()
    except OSError:
        return "missing"
    size = stat.st_size
    if size >= 1024 * 1024:
        shown = f"{size / (1024 * 1024):.1f} MB"
    elif size >= 1024:
        shown = f"{size / 1024:.1f} KB"
    else:
        shown = f"{size} B"
    when = datetime.fromtimestamp(stat.st_mtime, timezone.utc).strftime(
        "%Y-%m-%d %H:%M"
    )
    return f"{shown}, modified {when}"


def _tail(path: Path, lines: int) -> list[str]:
    """The last *lines* lines, without reading a large file into memory twice."""
    if lines <= 0:
        return []
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            block = min(size, 256 * 1024)
            fh.seek(size - block)
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    rows = text.splitlines()
    # A partial first line is an artifact of the byte window, not a log line.
    if block < size and rows:
        rows = rows[1:]
    return [row.rstrip() for row in rows[-lines:]]


def _home_of(text: str) -> str:
    """Replace this user's home directory with ``~``, so no name is in the report."""
    home = str(Path.home())
    if home and home != "/":
        text = text.replace(home, "~").replace(home.replace("/", "\\"), "~")
    return text


def report(
    *,
    lines: int = DEFAULT_LINES,
    checks: Iterable[object] | None = None,
) -> str:
    """Build the report.

    *checks* accepts anything with ``name``/``status``/``message`` attributes, which is
    what ``ultron.cli.doctor_cmd.CheckResult`` is; the caller decides whether running
    them is cheap enough in its context.
    """
    from ultron import __version__

    home = paths.get_config_dir()
    out: list[str] = [
        "Ultron diagnostics — paste this whole block into the report",
        f"generated: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"version: {__version__}",
        f"python: {platform.python_version()} ({platform.python_implementation()})",
        f"platform: {platform.platform()}",
        f"home: {home} ({_stamp(home) if home.exists() else 'missing'})",
    ]

    config = paths.get_config_path()
    out.append(f"config: {config} ({_stamp(config)})")

    ports = _read_ports(home / "ports.json")
    if ports:
        out.append("ports: " + " ".join(f"{k}={v}" for k, v in ports.items()))
    else:
        out.append("ports: none published (defaults: api 8000, hud 5173)")

    out.append(f"daemon: {_daemon_line(home)}")

    results = list(checks or [])
    if results:
        out.append("checks:")
        for check in results:
            name = getattr(check, "name", "?")
            status = getattr(check, "status", "?")
            message = str(getattr(check, "message", "")).splitlines()[0]
            out.append(f"  {status:<4} {name}: {message}")

    out.append(f"logs ({home}):")
    for name in LOG_NAMES:
        out.append(f"  {name:<20} {_stamp(home / name)}")

    for name in LOG_NAMES:
        path = home / name
        tail = _tail(path, lines)
        if tail:
            out.append("")
            out.append(f"--- {name} (last {len(tail)} lines) ---")
            out.extend(tail)

    return _stripper.strip(_home_of("\n".join(out))) + "\n"


def _read_ports(path: Path) -> dict[str, int]:
    """Published ports, if any; a malformed file is simply not reported."""
    import json

    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        key: value
        for key, value in data.items()
        if key in ("api", "hud") and type(value) is int
    }


def _daemon_line(home: Path) -> str:
    """Running, or why not — the state files, without importing the daemon module."""
    import json

    try:
        state = json.loads((home / "server.json").read_text())
    except (OSError, ValueError):
        return "not running (no server.json)"
    if not isinstance(state, dict):
        return "not running (unreadable server.json)"
    pid = state.get("pid")
    host = state.get("host", "?")
    port = state.get("port", "?")
    if not isinstance(pid, int):
        return f"unknown (server.json has no pid; {host}:{port})"
    alive = _pid_alive(pid)
    return f"{'running' if alive else 'not running'} (pid {pid} on {host}:{port})"


def _pid_alive(pid: int) -> bool:
    from ultron.core.utils import process_alive

    return process_alive(pid)
