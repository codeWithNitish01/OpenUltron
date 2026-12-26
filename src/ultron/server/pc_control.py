"""Ultron PC control (Windows): open/close apps, system status, temp cleanup,
folder sizes, duplicate files, startup apps.

Safety model (OWASP LLM06 "excessive agency"): read-only and low-risk actions
run directly. Anything that closes, deletes or changes settings is only
*prepared* here and returned as {"confirm": ...}; the brain holds it and runs
``execute()`` only after the user's next message is a clear yes. Websites the
user didn't name themselves also need a yes, so injected text can't use the
browser to leak data to an attacker's URL.
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import webbrowser
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

import psutil

from ultron.core.utils import open_path

_MAC = sys.platform == "darwin"
_LINUX = sys.platform.startswith("linux")

# site -> when open_website last opened it. ponytail: time only; a tab closed
# within 3 minutes is "still open" until then.
_OPENED: dict[str, float] = {}


def _running(app: str) -> int | None:
    try:
        from ultron.server.desktop_control import app_window
    except Exception:  # not on Windows
        return None
    return app_window(app)


def _switch_to_tab(site: str) -> bool:
    try:
        from ultron.server.desktop_control import switch_to_tab
    except Exception:  # not on Windows
        return False
    return switch_to_tab(site)


def _showing(site: str) -> bool:
    """A window of the user's (not Ultron's) already shows this site, e.g. "GitHub - Edge"."""
    try:
        from ultron.server.desktop_control import _HWNDS, _find_hwnd
    except Exception:  # not on Windows
        return False
    name = site.split(".")[0]
    _HWNDS.pop(name, None)  # the tab may have changed since: look again
    return len(name) > 2 and _find_hwnd(name, name) is not None


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open/launch an app on the user's PC by name (e.g. Chrome, Edge, Notepad, VS Code, Spotify, Calculator, File Explorer, Settings).",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": (
                "Open a website in the USER'S OWN everyday browser (Edge/Chrome, where they are signed in), or search "
                "Google when given plain words. To read or click on that page afterwards, use desktop_elements and "
                "desktop_click with app 'Edge' (or 'Chrome'). Never call this again for a site already open."
            ),
            "parameters": {
                "type": "object",
                "properties": {"url_or_search": {"type": "string"}},
                "required": ["url_or_search"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_status",
            "description": "Current CPU, RAM and disk usage plus the apps using the most memory/CPU.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_app",
            "description": "Close a running app by name (asks the user to confirm first; unsaved work may be lost).",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clean_temp_files",
            "description": "Free disk space by deleting temporary files older than a day (shows the size and asks the user to confirm first).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "startup_apps",
            "description": "List apps that start automatically with Windows and whether each is enabled.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_startup_app",
            "description": "Enable or disable an app starting with Windows (asks the user to confirm first).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "enabled": {"type": "boolean"},
                },
                "required": ["name", "enabled"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "folder_sizes",
            "description": "Read-only disk-usage summary: the biggest folders under a path, each broken down one level further. Skips junctions/symlinks and cloud placeholders, caches for a minute and respects a time budget.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Folder to inspect; defaults to the user's home folder.",
                    },
                    "top": {
                        "type": "integer",
                        "description": "How many folders to list (default 10).",
                    },
                    "depth": {
                        "type": "integer",
                        "description": "How many levels of breakdown to keep (default 2).",
                    },
                    "refresh": {
                        "type": "boolean",
                        "description": "Ignore the short cache and rescan.",
                    },
                    "time_budget": {
                        "type": "number",
                        "description": "Seconds to spend at most (default 10).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_duplicates",
            "description": "Read-only duplicate-file report: groups files with identical content and shows the wasted space. Uses Everything (es.exe) to list files when it's installed, otherwise walks the folder. Never deletes anything.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Folder to scan; defaults to the user's home folder.",
                    },
                    "min_size": {
                        "type": "integer",
                        "description": "Ignore files smaller than this many bytes (default 1).",
                    },
                    "max_groups": {
                        "type": "integer",
                        "description": "How many duplicate groups to report (default 20).",
                    },
                    "time_budget": {
                        "type": "number",
                        "description": "Seconds to spend at most (default 10).",
                    },
                },
            },
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}

# Never offered for closing: killing these breaks Windows or Ultron itself.
_PROTECTED = {
    "system",
    "registry",
    "smss",
    "csrss",
    "wininit",
    "winlogon",
    "services",
    "lsass",
    "svchost",
    "dwm",
    "explorer",
    "fontdrvhost",
    "sihost",
    "ctfmon",
    "conhost",
    "audiodg",
    "memory compression",
    "python",
    "pythonw",
    "node",
    "uv",
    "ollama",
    "ollama app",
    "llama-server",
    "ultron",
    "msmpeng",
}

_ALIASES = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "paint": "mspaint",
    "file explorer": "explorer",
    "explorer": "explorer",
    "files": "explorer",
    "settings": "ms-settings:",
    "task manager": "taskmgr",
    "terminal": "wt",
    "cmd": "cmd",
    "command prompt": "cmd",
    "powershell": "powershell",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "control panel": "control",
}

# Full app names on Linux, tried when no installed app has the spoken name itself.
_VS_CODE = ("visual studio code", "code - oss")
_LINUX_ALIASES = {
    "settings": ("system settings",),
    "vs code": _VS_CODE,
    "vscode": _VS_CODE,
    "visual studio code": _VS_CODE,
}
_FILE_MANAGER = {"files", "file explorer", "explorer", "file manager"}
# Never closed on Linux: the desktop itself, and programs that run many other things.
_LINUX_PROTECTED = re.compile(
    r"systemd|plasmashell|kwin.*|gnome-shell|xorg|xwayland|sway|hyprland"
    r"|python[\d.]*|(ba|da|fi|z)?sh|env|flatpak|snap|java|electron\d*|gjs|perl|wine.*"
)


# -- helpers -------------------------------------------------------------------


def _app_dirs() -> list[Path]:
    """Where macOS keeps apps: the Start Menu's equivalent."""
    return [
        Path("/Applications"),
        Path("/System/Applications"),
        Path("/Applications/Utilities"),
        Path.home() / "Applications",
    ]


def _desktop_dirs() -> list[Path]:
    """Where Linux keeps apps' .desktop files, the user's own first (XDG base dirs)."""
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    system = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    dirs = [Path(d) for d in (home, *system.split(":"))]
    return [d / "applications" for d in dirs if d.is_absolute()]


def _desktop_entry(path: Path) -> dict[str, str]:
    """The untranslated keys of a .desktop file's main section."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:  # e.g. a link left behind by an uninstalled app
        return {}
    main = text.partition("[Desktop Entry]")[2].partition("\n[")[0]
    return dict(re.findall(r"^(\w+)[ \t]*=[ \t]*(.*?)[ \t]*$", main, re.M))


def _linux_apps() -> dict[str, Path]:
    """The apps a Linux desktop shows in its menu, by name, then by kind ("web browser")."""
    here = set(filter(None, os.environ.get("XDG_CURRENT_DESKTOP", "").split(":")))
    entries: dict[str, tuple[Path, dict[str, str]]] = {}
    for root in _desktop_dirs():
        for path in sorted(root.rglob("*.desktop")):
            # The first file with an id wins, so a user's copy can also hide an app.
            app_id = "-".join(path.relative_to(root).parts)
            if app_id not in entries:
                entries[app_id] = path, _desktop_entry(path)
    shown = [
        (path, e)
        for path, e in entries.values()
        if e.get("Type") == "Application"
        and e.get("Name")
        and "true" not in (e.get("NoDisplay"), e.get("Hidden"))
        and not ("OnlyShowIn" in e and here.isdisjoint(e["OnlyShowIn"].split(";")))
        and here.isdisjoint(e.get("NotShowIn", "").split(";"))
    ]
    found: dict[str, Path] = {}
    for key in ("Name", "GenericName"):
        for path, e in shown:
            if e.get(key):
                found.setdefault(e[key].lower(), path)
    return found


def _linux_app(key: str, apps: dict[str, Path]) -> Path | None:
    """The app people mean by *key*: its name, a usual name for it, or whole words of one."""
    if not key or key in apps:
        return apps.get(key)
    # Whole words only: "word" must not open a password manager.
    word = re.compile(rf"(?<!\w){re.escape(key)}(?!\w)")
    names = [n for n in _LINUX_ALIASES.get(key, ()) if n in apps]
    names += sorted(filter(word.search, apps), key=len)
    return apps[names[0]] if names else None


def _linux_processes(want: str) -> list[psutil.Process]:
    """The user's processes of an app from the desktop's menu, by exact program name."""
    app = _linux_app("file manager" if want in _FILE_MANAGER else want, _linux_apps())
    if app is None:  # part of the desktop, or not an app: nothing to close
        return []
    try:
        command = shlex.split(_desktop_entry(app).get("Exec", ""))
    except ValueError:  # unbalanced quotes
        command = []
    while command and (Path(command[0]).name == "env" or "=" in command[0]):
        command.pop(0)  # env NAME=value program
    # Flatpak names the app's own program in an option.
    inner = [c.partition("=")[2] for c in command if c.startswith("--command=")]
    exes = {Path(c).name.lower() for c in inner or command[:1]}
    # Some start through a script of another name: google-chrome-stable runs chrome.
    exes |= {want, _ALIASES.get(want, want)}
    me = psutil.Process().username()
    return [
        p
        for p in psutil.process_iter(["name", "username"])
        if (exe := (p.info["name"] or "").lower()) in exes
        and p.info["username"] == me
        and exe not in _PROTECTED
        and not _LINUX_PROTECTED.fullmatch(exe)
    ]


def _start_menu_shortcuts() -> dict[str, Path]:
    """App name -> what opens it: Start Menu shortcuts on Windows, installed apps elsewhere."""
    if _MAC:
        # One level only: an .app bundle nests its own helper apps.
        found: dict[str, Path] = {}
        for root in _app_dirs():
            for app in root.glob("*.app"):
                found.setdefault(app.stem.lower(), app)
        return found
    if _LINUX:
        return _linux_apps()
    roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData"))
        / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
    ]
    found: dict[str, Path] = {}
    for root in roots:
        if root.exists():
            for lnk in root.rglob("*.lnk"):
                found.setdefault(lnk.stem.lower(), lnk)
    return found


def _match_processes(name: str) -> list[psutil.Process]:
    """Running user apps whose exe or friendly name matches *name*."""
    from ultron.server.app_tracker import _NAMES

    want = name.lower().strip().removesuffix(".exe")
    if _LINUX:
        return _linux_processes(want)
    exe_targets = {k for k, v in _NAMES.items() if want in v.lower() or want == k}
    exe_targets.add(_ALIASES.get(want, want))
    procs = []
    for p in psutil.process_iter(["name", "username"]):
        exe = (p.info["name"] or "").lower().removesuffix(".exe")
        if exe in _PROTECTED or not p.info.get("username"):
            continue
        if exe in exe_targets or (len(want) >= 4 and want in exe):
            procs.append(p)
    return procs


def _iter_old_regular_files(
    temp_dir: Path, older_than: float
) -> Iterator[tuple[Path, os.stat_result]]:
    """Yield old regular files, skipping hidden entries at the temp root."""
    for root, dirs, files in os.walk(temp_dir):
        at_temp_root = Path(root) == temp_dir
        if at_temp_root:
            # Hidden temp-root entries can be live sockets, locks, or directories.
            dirs[:] = [name for name in dirs if not name.startswith(".")]

        for name in files:
            if at_temp_root and name.startswith("."):
                continue

            path = Path(root) / name
            try:
                info = os.lstat(path)
                if stat.S_ISREG(info.st_mode) and info.st_mtime < older_than:
                    yield path, info
            except OSError:
                pass


def _dir_size(path: Path, older_than: float) -> tuple[int, int]:
    size = count = 0
    for _file_path, info in _iter_old_regular_files(path, older_than):
        size += info.st_size
        count += 1
    return size, count


def _temp_dirs() -> list[Path]:
    """Return existing platform temp directories for cleanup."""
    if sys.platform == "win32":
        candidates = [Path(temp) for temp in (os.environ.get("TEMP", ""),) if temp]
        candidates.append(Path(r"C:\Windows\Temp"))
    else:
        candidates = [
            Path(os.environ[key])
            for key in ("TMPDIR", "TMP", "TEMP")
            if os.environ.get(key)
        ]
        candidates.append(Path(tempfile.gettempdir()))
        if sys.platform.startswith("linux"):
            candidates.append(Path("/tmp"))

    cwd = Path.cwd().resolve()
    return [
        d
        for d in dict.fromkeys(candidates)
        if str(d) and d.exists() and d.resolve() != cwd
    ]


# -- disk tools (read-only): folder sizes and duplicate files -------------------

# Windows attributes that make a walk wrong or slow: reparse points (junctions,
# symlinks: counted twice or looped) and cloud placeholders (OneDrive: the size
# is the remote size and touching one downloads the file).
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_PLACEHOLDER_ATTRS = (
    getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x1000)
    | getattr(stat, "FILE_ATTRIBUTE_RECALL_ON_OPEN", 0x40000)
    | getattr(stat, "FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS", 0x400000)
)

_USAGE_TTL = 60.0  # seconds a folder-size answer is reused
_USAGE_CACHE: dict[tuple[str, int, int], tuple[float, dict[str, Any]]] = {}
_PARTIAL_HASH_BYTES = 64 * 1024


def _now() -> float:
    return time.monotonic()


def _skip_attributes(attrs: int) -> bool:
    return bool(attrs & (_REPARSE_POINT | _PLACEHOLDER_ATTRS))


def _skip_stat(info: os.stat_result) -> bool:
    return _skip_attributes(getattr(info, "st_file_attributes", 0))


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"  # unreachable: TB is the last unit


def _usage_node() -> dict[str, Any]:
    return {"size": 0, "files": 0, "skipped": 0, "truncated": False, "children": {}}


def _scan_usage(root: Path, depth: int, deadline: float) -> dict[str, Any]:
    """Total size under *root*, keeping the per-child breakdown down to *depth*.

    Iterative on purpose: a deep tree must not hit Python's recursion limit.
    Reparse points and cloud placeholders are skipped (see _skip_stat).
    """
    top = _usage_node()
    # frame: [path, level, node, scandir iterator or None, keep children, name]
    stack: list[list[Any]] = [[Path(root), 0, top, None, True, ""]]
    while stack:
        if _now() > deadline:
            for frame in stack:
                frame[2]["truncated"] = True
            for i in range(len(stack) - 1, 0, -1):  # fold partial sizes outward
                child, parent = stack[i], stack[i - 1]
                for key in ("size", "files", "skipped"):
                    parent[2][key] += child[2][key]
            break
        frame = stack[-1]
        path, level, node = frame[0], frame[1], frame[2]
        if frame[3] is None:
            try:
                frame[3] = os.scandir(path)
            except OSError:
                stack.pop()
                continue
        try:
            entry = next(frame[3])
        except StopIteration:
            frame[3].close()
            stack.pop()
            if stack:
                parent = stack[-1][2]
                for key in ("size", "files", "skipped"):
                    parent[key] += node[key]
                parent["truncated"] = parent["truncated"] or node["truncated"]
                if frame[4]:
                    parent["children"][frame[5]] = node
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if entry.is_symlink() or _skip_stat(info):
            node["skipped"] += 1
            continue
        if entry.is_dir(follow_symlinks=False):
            stack.append(
                [
                    Path(entry.path),
                    level + 1,
                    _usage_node(),
                    None,
                    level < depth,
                    entry.name,
                ]
            )
        else:
            node["size"] += info.st_size
            node["files"] += 1
    return top


def _folder_summary(
    root: Path, top_n: int, depth: int, refresh: bool, budget: float
) -> dict[str, Any]:
    """Top folders by size under *root*, with a short cache and a time budget."""
    key = (str(root), top_n, depth)
    now = _now()
    hit = _USAGE_CACHE.get(key)
    if not refresh and hit and now - hit[0] < _USAGE_TTL:
        return {**hit[1], "cached": True}

    tree = _scan_usage(root, depth, now + budget)

    def top_rows(node: dict[str, Any]) -> list[dict[str, Any]]:
        rows = [
            {
                "name": name,
                "size_bytes": child["size"],
                "size": _human_size(child["size"]),
                "files": child["files"],
            }
            for name, child in node["children"].items()
        ]
        rows.sort(key=lambda row: -row["size_bytes"])
        return rows[:top_n]

    result: dict[str, Any] = {
        "path": str(root),
        "size_bytes": tree["size"],
        "size": _human_size(tree["size"]),
        "files": tree["files"],
        "skipped": tree["skipped"],
        "truncated": tree["truncated"],
        "cached": False,
        "top": [],
    }
    for row in top_rows(tree):
        child = tree["children"][row["name"]]
        row["folders"] = top_rows(child) if child["children"] else []
        result["top"].append(row)
    _USAGE_CACHE[key] = (now, result)
    return result


def _everything_exe() -> str | None:
    """Everything's command-line tool, when it is installed (Windows-only app)."""
    names = ("es.exe", "es") if sys.platform == "win32" else ("es.exe",)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _everything_paths(exe: str, root: Path, deadline: float) -> list[Path] | None:
    """Every file Everything knows under *root*, or None when the query failed."""
    try:
        done = subprocess.run(
            [exe, "-path", str(root), "-n", "1000000"],
            capture_output=True,
            text=True,
            timeout=max(1.0, deadline - _now()),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    paths: list[Path] = []
    for line in done.stdout.splitlines():
        line = line.strip()
        if line:
            path = Path(line)
            paths.append(path if path.is_absolute() else root / path)
    return paths


def _walk_files(root: Path, deadline: float) -> Iterator[tuple[Path, int]]:
    """Regular files under *root* as (path, size), skipping links/placeholders."""
    for dirpath, dirnames, filenames in os.walk(root):
        if _now() > deadline:
            return
        current = Path(dirpath)
        keep = []
        for name in dirnames:
            path = current / name
            try:
                if path.is_symlink() or _skip_stat(os.lstat(path)):
                    continue
            except OSError:
                continue
            keep.append(name)
        dirnames[:] = keep
        for name in filenames:
            path = current / name
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and not _skip_stat(info):
                yield path, info.st_size


def _hash_file(path: Path, limit: int | None = None) -> str | None:
    """blake2b of a file (or its first *limit* bytes); None when unreadable."""
    digest = hashlib.blake2b()
    read = 0
    try:
        with path.open("rb") as handle:
            while True:
                want = _PARTIAL_HASH_BYTES
                if limit is not None:
                    want = min(want, limit - read)
                    if want <= 0:
                        break
                chunk = handle.read(want)
                if not chunk:
                    break
                digest.update(chunk)
                read += len(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _duplicate_groups(
    root: Path, min_size: int, max_groups: int, deadline: float
) -> dict[str, Any]:
    """Group identical files by size, then partial hash, then full hash."""
    exe = _everything_exe()
    source = "walk"
    files: list[tuple[Path, int]] = []
    if exe:
        listed = _everything_paths(exe, root, deadline)
        if listed is not None:
            source = "everything"
            for path in listed:
                try:
                    info = os.lstat(path)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode) and not _skip_stat(info):
                    files.append((path, info.st_size))
    if source == "walk":
        files = list(_walk_files(root, deadline))

    # Hard links to one file are one file, not copies: counting them would
    # report space as wasted that is only stored once.
    seen: set[tuple[int, int]] = set()
    unique: list[tuple[Path, int]] = []
    for path, size in files:
        try:
            info = os.lstat(path)
        except OSError:
            continue
        if info.st_ino:
            key = (info.st_dev, info.st_ino)
            if key in seen:
                continue
            seen.add(key)
        unique.append((path, size))
    files = unique

    by_size: dict[int, list[Path]] = {}
    for path, size in files:
        if size >= min_size:
            by_size.setdefault(size, []).append(path)

    groups: list[dict[str, Any]] = []
    truncated = False
    ranked = sorted(by_size.items(), key=lambda kv: -kv[0] * (len(kv[1]) - 1))
    for size, paths in ranked:
        if len(paths) < 2:
            continue
        if _now() > deadline:
            truncated = True
            break
        by_partial: dict[str, list[Path]] = {}
        for path in paths:
            digest = _hash_file(path, _PARTIAL_HASH_BYTES)
            if digest is not None:
                by_partial.setdefault(digest, []).append(path)
        for same_partial in by_partial.values():
            if len(same_partial) < 2:
                continue
            by_full: dict[str, list[Path]] = {}
            for path in same_partial:
                digest = _hash_file(path)
                if digest is not None:
                    by_full.setdefault(digest, []).append(path)
            for same in by_full.values():
                if len(same) > 1:
                    wasted = size * (len(same) - 1)
                    groups.append(
                        {
                            "size_bytes": size,
                            "size": _human_size(size),
                            "wasted_bytes": wasted,
                            "wasted": _human_size(wasted),
                            "paths": sorted(str(path) for path in same),
                        }
                    )

    groups.sort(key=lambda group: -group["wasted_bytes"])
    total_wasted = sum(group["wasted_bytes"] for group in groups)
    return {
        "root": str(root),
        "source": source,
        "files_seen": len(files),
        "group_count": len(groups),
        "groups": groups[:max_groups],
        "total_wasted_bytes": total_wasted,
        "total_wasted": _human_size(total_wasted),
        "truncated": truncated,
    }


_RUN_KEYS = [
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"),
    ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Run"),
]
_APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


def _startup_entries() -> list[dict[str, Any]]:
    import winreg

    out = []
    for hive_name, key in _RUN_KEYS:
        hive = (
            winreg.HKEY_CURRENT_USER
            if hive_name == "HKCU"
            else winreg.HKEY_LOCAL_MACHINE
        )
        try:
            with winreg.OpenKey(hive, key) as k:
                i = 0
                while True:
                    try:
                        name, _cmd, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    enabled = True
                    try:  # Task Manager's on/off flag: first byte 0x03 = disabled
                        with winreg.OpenKey(hive, _APPROVED) as a:
                            enabled = winreg.QueryValueEx(a, name)[0][0] != 3
                    except OSError:
                        pass
                    out.append({"name": name, "enabled": enabled, "scope": hive_name})
        except OSError:
            pass
    return out


# -- tools (called by the brain) ------------------------------------------------


def run(name: str, args: dict[str, Any], said: str) -> Any:
    """Run a tool. Returns a result, or {"confirm": text, "action": ..., "args": ...}."""
    if name == "open_app":
        target = str(args.get("name", "")).strip()
        # "the Edge browser", "Calculator app" -> "edge", "calculator"
        key = re.sub(
            r"^(the|my)\s+|\s+(browser|app|application|program)$", "", target.lower()
        ).strip()
        # Already open? Bring it forward rather than start one more copy each time.
        if not re.search(r"\bnew\b|\banother\b", said, re.I) and (
            hwnd := _running(key)
        ):
            from ultron.server.desktop_control import focus

            focus(hwnd)
            return f"{target} was already open; I brought it to the front."
        if _LINUX and key in _FILE_MANAGER:
            open_path(str(Path.home()))  # whichever file manager is the default
            return f"Opened {target}."
        if key in _ALIASES and not _MAC and not _LINUX:  # Windows targets
            open_path(_ALIASES[key])  # a fixed allow-list target
            return f"Opened {target}."
        lnks = _start_menu_shortcuts()
        hit = _linux_app(key, lnks) if _LINUX else lnks.get(key)
        if hit is None and not _LINUX:
            partial = [p for n, p in lnks.items() if key in n]
            if _MAC:  # whole words first, then the shortest name: "codex" -> Codex, not CodexBar
                partial.sort(
                    key=lambda p: (
                        not re.search(rf"\b{re.escape(key)}\b", p.stem.lower()),
                        len(p.stem),
                    )
                )
            hit = partial[0] if partial else None
        if hit and hit.suffix == ".desktop":
            # Not xdg-open, which shows the file in an editor. A session of its own
            # keeps the app open when Ultron is stopped with Ctrl+C.
            subprocess.run(
                ["gio", "launch", str(hit)], check=True, start_new_session=True
            )
            return f"Opened {_desktop_entry(hit)['Name']}."
        if hit:
            open_path(str(hit))  # noqa: S606 -- a Start Menu shortcut / installed app
            return f"Opened {hit.stem}."
        return f"I couldn't find an app called {target} on this PC."

    if name == "open_website":
        raw = str(args.get("url_or_search", "")).strip()[:300]
        if not raw:
            return "Nothing to open."
        looks_url = "." in raw.split()[0] and " " not in raw
        if not looks_url:
            webbrowser.open(f"https://www.google.com/search?q={quote_plus(raw)}")
            return f"Searching Google for {raw}."
        url = raw if raw.startswith(("http://", "https://")) else f"https://{raw}"
        host = (urlparse(url).hostname or "").lower()
        if urlparse(url).scheme not in ("http", "https") or not host:
            return "That isn't a web address I can open."
        base = host.removeprefix("www.")
        # The site in a tab already (any browser window): switch to it, no new tab.
        # Only for the bare site: "github.com/x/y" may be another page of it.
        if urlparse(url).path in ("", "/") and _switch_to_tab(base):
            return f"{host} was already open; I switched to its tab."
        if time.monotonic() - _OPENED.get(base, -1e9) < 180 or _showing(
            base
        ):  # no duplicate tabs
            return (
                f"{host} is already open in the user's browser. Use desktop_elements and "
                "desktop_click with app 'Edge' to read or click on it."
            )
        if base.split(".")[0] in said.lower() or base in said.lower():
            webbrowser.open(url)
            _OPENED[base] = time.monotonic()
            return f"Opened {host}."
        # Not named by the user: could be injected (data exfiltration via URL).
        return {
            "confirm": f"I'd like to open {host}. Say yes to open it, or cancel.",
            "action": "open_url",
            "args": {"url": url},
        }

    if name == "system_status":
        disk = shutil.disk_usage("C:\\")
        mem = psutil.virtual_memory()
        # ponytail: rank by memory only; timing CPU per process took ~10 s on
        # this laptop. Overall CPU % is still reported.
        heavy: dict[str, float] = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                n = (p.info["name"] or "?").removesuffix(".exe")
                heavy[n] = heavy.get(n, 0.0) + p.info["memory_info"].rss / 2**20
            except (psutil.Error, AttributeError):
                pass
        top = sorted(heavy.items(), key=lambda kv: -kv[1])[:6]
        return {
            "cpu_pct": psutil.cpu_percent(0.3),
            "ram_used_pct": mem.percent,
            "ram_free_gb": round(mem.available / 2**30, 1),
            "disk_c_free_gb": round(disk.free / 2**30, 1),
            "disk_c_used_pct": round(disk.used / disk.total * 100),
            "top_apps_by_memory": [{"app": n, "ram_mb": round(m)} for n, m in top],
        }

    if name == "close_app":
        target = str(args.get("name", "")).strip()
        procs = _match_processes(target)
        if not procs:
            return f"{target} isn't running (or it's a protected system app I won't close)."
        exe = procs[0].info["name"].removesuffix(".exe")
        return {
            "confirm": f"I'm about to close {exe} ({len(procs)} process{'es' if len(procs) > 1 else ''}). "
            "Unsaved work there may be lost. Say yes to close it, or cancel.",
            "action": "close_app",
            "args": {"name": target},
        }

    if name == "clean_temp_files":
        cutoff = time.time() - 86400
        total = count = 0
        for d in _temp_dirs():
            s, c = _dir_size(d, cutoff)
            total, count = total + s, count + c
        if not count:
            return "There are no old temp files to clean."
        return {
            "confirm": f"I can delete {count} temp files older than a day, freeing about {total / 2**20:.0f} MB. "
            "Say yes to clean them, or cancel.",
            "action": "clean_temp",
            "args": {},
        }

    if name == "startup_apps":
        return {"startup_apps": _startup_entries()}

    if name == "set_startup_app":
        target = str(args.get("name", "")).strip().lower()
        enable = bool(args.get("enabled"))
        hit = next(
            (e for e in _startup_entries() if target and target in e["name"].lower()),
            None,
        )
        if hit is None:
            return f"No startup app matches {target}."
        if hit["scope"] == "HKLM":
            return f"{hit['name']} is set for all users; changing it needs administrator rights, so use Task Manager > Startup apps."
        verb = "enable" if enable else "disable"
        return {
            "confirm": f"I'm about to {verb} {hit['name']} starting with Windows. Say yes to confirm, or cancel.",
            "action": "set_startup",
            "args": {"name": hit["name"], "enabled": enable},
        }

    if name == "folder_sizes":
        raw = str(args.get("path", "") or "").strip()
        root = Path(raw).expanduser() if raw else Path.home()
        if not root.is_dir():
            return f"{root} isn't a folder I can read."
        top_n = max(1, min(int(args.get("top") or 10), 50))
        depth = max(1, min(int(args.get("depth") or 2), 3))
        budget = max(1.0, min(float(args.get("time_budget") or 10), 60.0))
        return _folder_summary(
            root.resolve(), top_n, depth, bool(args.get("refresh")), budget
        )

    if name == "find_duplicates":
        raw = str(args.get("path", "") or "").strip()
        root = Path(raw).expanduser() if raw else Path.home()
        if not root.is_dir():
            return f"{root} isn't a folder I can read."
        min_size = max(1, int(args.get("min_size") or 1))
        max_groups = max(1, min(int(args.get("max_groups") or 20), 100))
        budget = max(1.0, min(float(args.get("time_budget") or 10), 60.0))
        return _duplicate_groups(root.resolve(), min_size, max_groups, _now() + budget)

    return f"Unknown PC tool {name}"


def execute(action: str, args: dict[str, Any]) -> str:
    """Run a user-approved action prepared by run()."""
    if action == "open_url":
        webbrowser.open(args["url"])
        return f"Opened {urlparse(args['url']).hostname}."

    if action == "close_app":
        procs = _match_processes(args["name"])
        for p in procs:
            try:
                p.terminate()
            except psutil.Error:
                pass
        _gone, alive = psutil.wait_procs(procs, timeout=5)
        return (
            f"Closed {args['name']}."
            if not alive
            else f"Asked {args['name']} to close; {len(alive)} process(es) are still running."
        )

    if action == "clean_temp":
        cutoff = time.time() - 86400
        freed = deleted = 0
        for d in _temp_dirs():
            for path, info in _iter_old_regular_files(d, cutoff):
                try:
                    os.remove(path)
                    freed += info.st_size
                    deleted += 1
                except OSError:
                    pass  # in use or protected: skip
        return f"Done. Deleted {deleted} temp files and freed about {freed / 2**20:.0f} MB. Files in use were skipped."

    if action == "set_startup":
        import winreg

        flag = (b"\x02" if args["enabled"] else b"\x03") + b"\x00" * 11
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _APPROVED) as k:
            winreg.SetValueEx(k, args["name"], 0, winreg.REG_BINARY, flag)
        return f"{args['name']} will {'now' if args['enabled'] else 'no longer'} start with Windows."

    return f"Unknown action {action}"


if __name__ == "__main__":  # read-only self-check
    import json

    print(json.dumps(run("system_status", {}, ""), indent=1)[:600])
    print(run("startup_apps", {}, ""))
    print(
        "chrome procs:",
        len(_match_processes("chrome")),
        "| explorer protected:",
        _match_processes("explorer") == [],
    )
    print(
        "unnamed site:",
        run(
            "open_website", {"url_or_search": "evil.example/steal?x=1"}, "open my mail"
        )["action"],
    )
