"""Create Windows Desktop and Start Menu shortcuts for OpenUltron.

Run from the launcher (``Start Ultron.cmd --shortcuts``), from ``install.ps1`` (which
calls this module instead of writing shortcuts itself), or directly::

    python -m ultron.shortcuts
    python -m ultron.shortcuts --desktop --print

The shortcuts point at ``Start Ultron.cmd`` in this checkout (its folder is the
working directory), use ``frontend/public/favicon.ico`` when present and are
created through Windows Script Host (``WScript.Shell``) in PowerShell. On other
operating systems the functions raise ``RuntimeError``.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SHORTCUT_NAME = "OpenUltron.lnk"
DESCRIPTION = "OpenUltron voice assistant"
ICON_RELATIVE = Path("frontend") / "public" / "favicon.ico"


_FOLDERS_QUERY = (
    "powershell",
    "-NoProfile",
    "-NonInteractive",
    "-Command",
    "[Environment]::GetFolderPath('Desktop') + '|' + "
    "[Environment]::GetFolderPath('Programs')",
)


def _on_windows() -> bool:
    """Patchable seam: the tests run on Linux but exercise the Windows paths."""
    return os.name == "nt"


# Filled by _windows_folders(); one PowerShell call per process, not per shortcut.
_FOLDERS: dict[str, str] | None = None


def _windows_folders() -> dict[str, str]:
    """Desktop and Start Menu Programs as Windows itself resolves them.

    ``[Environment]::GetFolderPath`` follows the shell's own redirection, which the
    obvious guesses do not: with OneDrive backup on the Desktop is
    ``OneDrive\\Desktop`` rather than ``Path.home() / "Desktop"``, and a managed
    profile can move the Start Menu off ``%APPDATA%``. A folder Windows refuses to
    answer for comes back as ``""`` so the caller can fall back to its guess.
    """
    global _FOLDERS
    if _FOLDERS is not None:
        return _FOLDERS
    desktop = programs = ""
    try:
        proc = subprocess.run(
            _FOLDERS_QUERY,
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            desktop, _, programs = (proc.stdout or "").strip().partition("|")
    except (OSError, subprocess.SubprocessError):
        pass
    _FOLDERS = {"desktop": desktop.strip(), "programs": programs.strip()}
    return _FOLDERS


def desktop_dir() -> Path:
    """The user's Desktop folder (``ULTRON_DESKTOP_DIR`` overrides it, for tests)."""
    override = os.environ.get("ULTRON_DESKTOP_DIR", "").strip()
    if override:
        return Path(override)
    if _on_windows():
        found = _windows_folders()["desktop"]
        if found:
            return Path(found)
    return Path.home() / "Desktop"


def start_menu_dir() -> Path:
    """The user's Start Menu Programs folder (``ULTRON_START_MENU_DIR`` overrides)."""
    override = os.environ.get("ULTRON_START_MENU_DIR", "").strip()
    if override:
        return Path(override)
    if _on_windows():
        found = _windows_folders()["programs"]
        if found:
            return Path(found)
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def shortcut_targets(repo_root: Path | None = None) -> dict[str, Path]:
    """Paths for both shortcuts and what they launch."""
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    icon = root / ICON_RELATIVE
    return {
        "target": root / "Start Ultron.cmd",
        "working_dir": root,
        "icon": icon,
        "desktop": desktop_dir() / SHORTCUT_NAME,
        "start_menu": start_menu_dir() / SHORTCUT_NAME,
    }


def _ps_quote(value: str) -> str:
    """A PowerShell single-quoted literal."""
    return "'" + value.replace("'", "''") + "'"


def create_shortcut(
    shortcut_path: Path,
    target: Path,
    working_dir: Path,
    icon: Path | None = None,
    description: str = DESCRIPTION,
) -> Path:
    """Create one ``.lnk`` with WScript.Shell; returns the shortcut path."""
    if not _on_windows():
        raise RuntimeError("Windows shortcuts are only supported on Windows")
    shortcut_path = Path(shortcut_path)
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    icon_line = (
        f"$s.IconLocation = {_ps_quote(str(icon) + ',0')}"
        if icon is not None and Path(icon).is_file()
        else ""
    )
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$sh = New-Object -ComObject WScript.Shell; "
        f"$s = $sh.CreateShortcut({_ps_quote(str(shortcut_path))}); "
        f"$s.TargetPath = {_ps_quote(str(target))}; "
        f"$s.WorkingDirectory = {_ps_quote(str(working_dir))}; "
        f"$s.Description = {_ps_quote(description)}; "
        f"{icon_line}; "
        "$s.Save()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(
            f"Could not create shortcut {shortcut_path}: {detail[:200]}"
        )
    return shortcut_path


def create_windows_shortcuts(
    desktop: bool = True,
    start_menu: bool = True,
    repo_root: Path | None = None,
) -> dict[str, str]:
    """Create the requested shortcuts; returns ``{kind: path}`` for each one."""
    paths = shortcut_targets(repo_root)
    if not paths["target"].is_file():
        raise RuntimeError(f"Start Ultron.cmd not found at {paths['target']}")
    created: dict[str, str] = {}
    if desktop:
        created["desktop"] = str(
            create_shortcut(
                paths["desktop"],
                paths["target"],
                paths["working_dir"],
                paths["icon"],
            )
        )
    if start_menu:
        created["start_menu"] = str(
            create_shortcut(
                paths["start_menu"],
                paths["target"],
                paths["working_dir"],
                paths["icon"],
            )
        )
    return created


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ultron.shortcuts")
    ap.add_argument(
        "--desktop", action="store_true", help="create the Desktop shortcut"
    )
    ap.add_argument(
        "--start-menu", action="store_true", help="create the Start Menu shortcut"
    )
    ap.add_argument(
        "--print",
        dest="dry_run",
        action="store_true",
        help="show where the shortcuts would be created, without creating them",
    )
    args = ap.parse_args(argv)
    desktop = args.desktop or not args.start_menu
    start_menu = args.start_menu or not args.desktop
    paths = shortcut_targets()
    if args.dry_run:
        if desktop:
            print(f"[INFO] Desktop shortcut would be: {paths['desktop']}")
        if start_menu:
            print(f"[INFO] Start Menu shortcut would be: {paths['start_menu']}")
        print(f"[INFO] Target: {paths['target']}")
        return 0
    try:
        created = create_windows_shortcuts(
            desktop=desktop, start_menu=start_menu
        )
    except (RuntimeError, OSError) as exc:
        print(f"[X] Couldn't create shortcuts: {exc}")
        return 1
    labels = {"desktop": "Desktop shortcut", "start_menu": "Start Menu shortcut"}
    for kind, path in created.items():
        print(f"[OK] {labels[kind]}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
