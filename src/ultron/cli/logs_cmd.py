"""``ultron logs`` — where the log files are, and a redacted bundle to hand over.

A bug report needs the log, and the log directory is the one place a user cannot guess:
on Windows it is under ``%LOCALAPPDATA%``, not next to the shortcut. Listing the files
answers "where", and ``--zip`` answers "what do I send" without the user having to find
four files by hand — or to paste a key, or a sentence from their kitchen, by accident.

The redaction and the report live in ``ultron.core.diagnostics``, which is also what
``ultron diagnostics`` prints: one block, one set of shapes, whichever way the user got
here.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import click

from ultron.core import diagnostics


def _home() -> Path:
    """Ultron's single directory; the logs live at its top level."""
    from ultron.core.paths import get_config_dir

    return get_config_dir()


def _size(n: int) -> str:
    return f"{n / 1024:.0f} KB" if n >= 1024 else f"{n} B"


def bundle(target: Path) -> Path:
    """Write the redacted bundle, turning a missing-log directory into a CLI error."""
    try:
        return diagnostics.write_bundle(target, home=_home())
    except diagnostics.BundleError as exc:
        raise click.ClickException(str(exc)) from exc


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
    files = diagnostics.log_files(root)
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
        click.echo("Run `ultron logs --zip` to bundle them, with keys and speech")
        click.echo("removed.")
        return

    stamp = datetime.now().strftime("ultron-logs-%Y%m%d-%H%M%S.zip")
    target = out or Path.cwd() / stamp
    written = bundle(target)
    click.echo(f"Wrote {written} ({_size(written.stat().st_size)})")
    click.echo("Keys, tokens and the speech lines are gone; read the rest once")
    click.echo("before you send it — log lines can still name files and folders.")
