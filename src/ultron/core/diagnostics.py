"""One text block that describes this installation well enough to act on it.

A user reporting "it doesn't work" has the facts scattered across four log files in a
directory they were never told about, a version number they can't see, and a config they
shouldn't paste. This gathers the part of that a maintainer actually needs into one
plain-text block, so it can be pasted into an issue — after the user has read it, which
is why the block says so instead of claiming to be safe.

Everything that leaves the machine passes through here: the block itself and the zip
bundle, which is the same redaction and the same report with the log files attached.
Three things are removed before either is written — credentials, the user's home
directory, and the lines where the desktop app logs what the microphone heard. The
speech lines are the ones a user cannot see coming: they are ordinary debug output, and
the words in them are whatever was said in the room.

Deliberately not a ``doctor`` run: doctor probes engines over the network and takes a
minute. Everything here is local and finishes immediately, because it is offered behind
a button in the HUD as well as on the command line.
"""

from __future__ import annotations

import platform
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from ultron.core import paths
from ultron.security.credential_stripper import CredentialStripper
from ultron.security.spoken_words import strip_spoken_text, without_spoken_lines

# Logs worth including, most useful first. desktop-services.log holds the output of the
# server and OmniRoute child processes, which is where a failed start actually says why.
LOG_NAMES = (
    "desktop.log",
    "server.log",
    "desktop-services.log",
    "cli.log",
)

DEFAULT_LINES = 60

# A bundle is for reading, not for archiving: the newest part of each file answers "why
# did it stop" without mailing a gigabyte, and the bundle says where it cut.
BUNDLE_BYTES = 2 * 1024 * 1024

_stripper = CredentialStripper()


class BundleError(Exception):
    """Nothing to bundle — a zip with only a report in it helps nobody."""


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


def log_files(root: Path | None = None) -> list[Path]:
    """The log files that exist, newest first.

    Rotation leaves ``desktop.log.1`` and friends behind; they are part of the story
    (the crash is often in the one that just rotated), so they are listed and bundled.
    Every other file in the directory — ``config.toml``, ``cloud-keys.env`` — is
    settings, not diagnostics, and never leaves the machine.
    """
    base = root or paths.get_config_dir()
    found = [p for p in base.glob("*.log*") if p.is_file()]
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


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


def _bundle_tail(path: Path, limit: int) -> tuple[str, int, bool]:
    """The end of a file, the file's size, and whether anything was dropped.

    Reading from the end rather than slurping the file keeps a 400 MB log from becoming
    a 400 MB allocation on the machine that is already in trouble.
    """
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > limit:
                fh.seek(size - limit)
                fh.readline()  # the rest of a line that started before the cut
                cut = True
            else:
                cut = False
            raw = fh.read()
    except OSError:
        return "", 0, False
    return raw.decode("utf-8", errors="replace"), size, cut


def _home_of(text: str) -> str:
    """Replace this user's home directory with ``~``, so no name is in the report."""
    home = str(Path.home())
    if home and home != "/":
        text = text.replace(home, "~").replace(home.replace("/", "\\"), "~")
    return text


def _report_paths(home: Path) -> list[Path]:
    """The four logs we always name, then any rotated file the glob turns up."""
    known = [home / name for name in LOG_NAMES]
    return known + [p for p in log_files(home) if p not in known]


def report(
    *,
    lines: int = DEFAULT_LINES,
    checks: Iterable[object] | None = None,
    home: Path | None = None,
    bundled: dict[str, tuple[int, int, bool]] | None = None,
) -> str:
    """Build the report.

    *checks* accepts anything with ``name``/``status``/``message`` attributes, which is
    what ``ultron.cli.doctor_cmd.CheckResult`` is; the caller decides whether running
    them is cheap enough in its context. *bundled* is what a zip writer kept of each
    log, so the reader knows a file was cut.
    """
    from ultron import __version__

    base = home or paths.get_config_dir()
    out: list[str] = [
        "Ultron diagnostics — read this, then paste the whole block into the report",
        "redacted: keys, tokens, emails, home paths, Heard:/Burst: speech lines",
        f"generated: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"version: {__version__}",
        f"python: {platform.python_version()} ({platform.python_implementation()})",
        f"platform: {platform.platform()}",
        f"home: {base} ({_stamp(base) if base.exists() else 'missing'})",
    ]

    config = paths.get_config_path()
    out.append(f"config: {config} ({_stamp(config)})")

    ports = _read_ports(base / "ports.json")
    if ports:
        out.append("ports: " + " ".join(f"{k}={v}" for k, v in ports.items()))
    else:
        out.append("ports: none published (defaults: api 8000, hud 5173)")

    out.append(f"daemon: {_daemon_line(base)}")

    results = list(checks or [])
    if results:
        out.append("checks:")
        for check in results:
            name = getattr(check, "name", "?")
            status = getattr(check, "status", "?")
            message = str(getattr(check, "message", "")).splitlines()[0]
            out.append(f"  {status:<4} {name}: {message}")

    listed = _report_paths(base)
    out.append(f"logs ({base}):")
    for path in listed:
        out.append(f"  {path.name:<20} {_stamp(path)}")
    if len(listed) > len(LOG_NAMES):
        # Rotation leaves files behind; naming them is the point, quoting all of them is
        # not — the bundle carries every file, so the reader is told where to look.
        out.append("  (rotated files are listed; their newest lines are in the bundle)")

    for path in [base / name for name in LOG_NAMES]:
        tail, withheld = without_spoken_lines(_tail(path, lines))
        if not tail and not withheld:
            continue
        out.append("")
        if not tail:
            out.append(f"--- {path.name} (all {withheld} recent lines were speech) ---")
            continue
        note = f", {withheld} speech lines withheld" if withheld else ""
        out.append(f"--- {path.name} (last {len(tail)} lines{note}) ---")
        out.extend(tail)

    if bundled:
        out.append("")
        out.append("bundle: the newest part of each log, keys and speech removed")
        for name, (kept, total, cut) in bundled.items():
            suffix = ", truncated" if cut else ""
            out.append(f"  {name}: kept {kept} of {total} bytes{suffix}")

    text = _stripper.strip(strip_spoken_text(_home_of("\n".join(out))))
    return text + "\n"


def write_bundle(
    out: Path,
    *,
    home: Path | None = None,
    limit: int | None = None,
) -> Path:
    """Write the redacted zip bundle and return its path.

    The report inside is the same block ``ultron diagnostics`` prints, minus the quoted
    tails: the whole file is next to it in the archive, so repeating its last lines
    would only make the report longer. Each log goes in with its newest bytes only, and
    stripping happens on the way in, so a key or a spoken sentence in a log is never in
    the archive even for the moment it takes to zip.
    """
    base = home or paths.get_config_dir()
    cap = BUNDLE_BYTES if limit is None else limit
    files = log_files(base)
    if not files:
        raise BundleError(
            f"No log files in {base} yet. Start Ultron, then try this again."
        )
    kept: dict[str, tuple[int, int, bool]] = {}
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in files:
                text, total, cut = _bundle_tail(path, cap)
                body = _stripper.strip(strip_spoken_text(text))
                kept[path.name] = (len(body), total, cut)
                zf.writestr(path.name, body)
            zf.writestr("report.txt", report(lines=0, home=base, bundled=kept))
    except OSError as exc:
        raise BundleError(f"Could not write the bundle: {exc}") from exc
    return out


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
