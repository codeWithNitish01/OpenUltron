"""``ultron logs`` — where the log files are, and a redacted bundle to hand over.

A bug report needs the log, and the log directory is the one place a user cannot
guess: on Windows it is under ``%LOCALAPPDATA%``, not next to the shortcut. Listing
the files answers "where", and ``--zip`` answers "what do I send" without the user
having to find four files by hand — or to paste a key by accident, which is why
everything that goes into the bundle is stripped before it is written.
"""

from __future__ import annotations

import platform
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import click

from ultron.security.credential_stripper import CredentialStripper

# A bundle is for reading, not for archiving: the newest part of each file answers
# "why did it stop" without mailing a gigabyte, and the bundle says where it cut.
BUNDLE_BYTES = 2 * 1024 * 1024


def _home() -> Path:
    """Ultron's single directory; the logs live at its top level."""
    from ultron.core.paths import get_config_dir

    return get_config_dir()


def log_files(root: Path) -> list[Path]:
    """The log files that exist, newest first.

    Rotation leaves ``desktop.log.1`` and friends behind; they are part of the story
    (the crash is often in the one that just rotated), so they are listed and bundled
    too. Every other file in the directory — ``config.toml``, ``cloud-keys.env`` — is
    settings, not diagnostics, and never leaves the machine.
    """
    found = [p for p in root.glob("*.log*") if p.is_file()]
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def _tail(path: Path, limit: int) -> tuple[str, bool]:
    """The end of a file, and whether anything was dropped.

    Reading from the end rather than slurping the file keeps a 400 MB log from
    becoming a 400 MB allocation on the machine that is already in trouble.
    """
    size = path.stat().st_size
    with open(path, "rb") as fh:
        if size > limit:
            fh.seek(size - limit)
            fh.readline()  # the rest of a line that started before the cut
            cut = True
        else:
            cut = False
        raw = fh.read()
    return raw.decode("utf-8", errors="replace"), cut


def _report(root: Path, kept: dict[str, tuple[int, bool]]) -> str:
    """What the reader of the bundle needs before the log lines make sense."""
    import ultron

    rows = [
        "Ultron log bundle",
        "",
        f"created: {datetime.now().isoformat(timespec='seconds')}",
        f"version: {ultron.__version__}",
        f"platform: {platform.platform()}",
        f"python: {sys.version.split()[0]}",
        f"home: {root}",
        "",
        "Logs are cut to their newest bytes, and keys and tokens are replaced with",
        "[REDACTED:...] before they are written here.",
        "",
    ]
    for name, (size, cut) in kept.items():
        rows.append(f"{name}: {size} bytes{', truncated' if cut else ''}")
    return "\n".join(rows) + "\n"


def write_bundle(root: Path, out: Path, files: list[Path], limit: int) -> Path:
    """Write the redacted bundle and return its path.

    The stripping happens on the way in, so a key in the log is never on disk in the
    zip even for the moment it takes to zip it.
    """
    stripper = CredentialStripper()
    kept: dict[str, tuple[int, bool]] = {}
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            text, cut = _tail(path, limit)
            kept[path.name] = (len(text), cut)
            zf.writestr(path.name, stripper.strip(text))
        zf.writestr("report.txt", stripper.strip(_report(root, kept)))
    return out


def _size(n: int) -> str:
    return f"{n / 1024:.0f} KB" if n >= 1024 else f"{n} B"


@click.command("logs")
@click.option(
    "--zip",
    "make_zip",
    is_flag=True,
    default=False,
    help="Write a redacted bundle of every log file, to send with a bug report.",
)
@click.option(
    "--out",
    "out",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Where to put the bundle (default: the current directory).",
)
def logs(make_zip: bool, out: Path | None) -> None:
    """List Ultron's log files, or bundle them for a bug report."""
    root = _home()
    files = log_files(root)
    if not make_zip:
        click.echo(f"Logs are in {root}")
        if not files:
            click.echo("No log files there yet. Start Ultron, then look again.")
            return
        for path in files:
            when = datetime.fromtimestamp(path.stat().st_mtime)
            click.echo(
                f"  {path.name:<22} {_size(path.stat().st_size):>9}"
                f"   {when.strftime('%Y-%m-%d %H:%M')}"
            )
        click.echo("")
        click.echo("Run `ultron logs --zip` to bundle them, with keys removed.")
        return

    if not files:
        raise click.ClickException(
            f"No log files in {root} yet. Start Ultron, then run this again."
        )
    stamp = datetime.now().strftime("ultron-logs-%Y%m%d-%H%M%S.zip")
    target = out or Path.cwd() / stamp
    try:
        written = write_bundle(root, target, files, BUNDLE_BYTES)
    except OSError as exc:
        raise click.ClickException(f"Could not write the bundle: {exc}") from exc
    click.echo(f"Wrote {written} ({_size(written.stat().st_size)})")
    click.echo("Keys and tokens were replaced with [REDACTED:...]. Read it once")
    click.echo(
        "before you send it: log lines can still name files you may not want out."
    )
