"""Ultron PC control (Windows): open/close apps, system status, temp cleanup,
startup apps.

Safety model (OWASP LLM06 "excessive agency"): read-only and low-risk actions
run directly. Anything that closes, deletes or changes settings is only
*prepared* here and returned as {"confirm": ...}; the brain holds it and runs
``execute()`` only after the user's next message is a clear yes. Websites the
user didn't name themselves also need a yes, so injected text can't use the
browser to leak data to an attacker's URL.
"""

from __future__ import annotations

import ctypes
import os
import re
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
            "name": "outdated_winget_packages",
            "description": "List installed winget packages that have an update available (read-only; runs winget upgrade --include-unknown, installs nothing).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "outdated_store_apps",
            "description": "List Microsoft Store apps with updates available via winget --source msstore (read-only). Reports plainly if Store sign-in is required; never prompts or installs.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pending_windows_updates",
            "description": "List pending Windows updates via the Microsoft.Update.Session COM search (read-only; installs nothing).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "driver_problem_report",
            "description": "Report devices with driver problems via pnputil /enum-devices /problem (read-only; drivers are never installed or updated from here).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pc_maintenance_summary",
            "description": "Run all read-only PC maintenance checks (winget packages, Store apps, Windows updates, problem devices) and return a short report.",
            "parameters": {"type": "object", "properties": {}, "required": []},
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


# -- PC maintenance (read-only: every action is a query, never an install) ------

# No console window for the hidden helper processes we spawn.
_CREATE_NO_WINDOW = 0x08000000


def _query(argv: list[str], timeout: float = 180) -> dict[str, Any]:
    """Run one fixed, read-only command and return its text. Never raises.

    argv is always a literal list built below -- no user text and no shell --
    so a maintenance check can only ever query, never install anything.
    """
    out: dict[str, Any] = {"ok": False, "output": "", "returncode": None, "error": ""}
    if shutil.which(argv[0]) is None:
        out["error"] = f"{argv[0]} is not installed or not on PATH."
        return out
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            # winget prints box-drawing and spinner glyphs; never crash on them.
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=_CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        out["error"] = f"{argv[0]} could not be run: {exc}"
        return out
    out["ok"] = True
    out["returncode"] = proc.returncode
    out["output"] = (proc.stdout or "") + (proc.stderr or "")
    return out


_WINGET_NOISE = (
    "upgrades available",
    "upgrade available",
    "no installed package found",
    "no applicable upgrade",
    "no packages found",
    "no package found",
)
_WINGET_COLUMNS = ("name", "id", "version", "available", "source")


def _parse_winget_upgrade(output: str) -> list[dict[str, str]]:
    """Rows of a winget upgrade table (Name/Id/Version/Available/Source).

    winget pads columns with spaces and package names contain spaces, so the
    column offsets are taken from the header line instead of splitting on
    whitespace.
    """
    rows: list[dict[str, str]] = []
    columns: dict[str, int] | None = None
    for line in output.splitlines():
        if not line.strip():
            continue
        if columns is None:
            if all(
                re.search(rf"\b{word}\b", line, re.I)
                for word in ("Name", "Id", "Available")
            ):
                columns = {}
                for match in re.finditer(r"\S+", line):
                    key = match.group(0).lower()
                    if key in _WINGET_COLUMNS:
                        columns[key] = match.start()
            continue
        if set(line.strip()) <= {"-"}:
            continue
        if any(hint in line.lower() for hint in _WINGET_NOISE):
            continue

        def column(key: str) -> str:
            start = columns.get(key)
            if start is None:
                return ""
            later = [pos for pos in columns.values() if pos > start]
            return line[start : min(later) if later else None].strip()

        package_id = column("id")
        available = column("available")
        if (
            not column("name")
            or not package_id
            or not available
            or available.lower() == "unknown"
            or not re.search(r"\d", available)
        ):
            continue  # footer, message or a row without a real update
        rows.append(
            {
                "name": column("name") or package_id,
                "id": package_id,
                "version": column("version"),
                "available": available,
                "source": column("source"),
            }
        )
    return rows


_SIGNIN_HINTS = (
    "sign in",
    "sign-in",
    "microsoft account",
    "msa account",
    "you must be logged in",
)


def _parse_store_upgrade(output: str) -> dict[str, Any]:
    """Outdated Store apps from `winget upgrade --source msstore` output."""
    lower = output.lower()
    if any(hint in lower for hint in _SIGNIN_HINTS):
        return {"needs_signin": True, "packages": []}
    return {"needs_signin": False, "packages": _parse_winget_upgrade(output)}


def _parse_pnputil_problem(output: str) -> list[dict[str, str]]:
    """Problem devices from `pnputil /enum-devices /problem` output."""
    devices: list[dict[str, str]] = []
    block: list[str] = []
    for line in [*output.splitlines(), ""]:
        if line.strip():
            block.append(line)
            continue
        fields: dict[str, str] = {}
        for entry in block:
            key, _, value = entry.partition(":")
            fields[key.strip().lower()] = value.strip()
        if fields.get("instance id") and fields.get("problem code"):
            code = fields["problem code"]
            match = re.search(r"CM_PROB_[A-Z0-9_]+", code)
            devices.append(
                {
                    "description": fields.get("device description", ""),
                    "instance_id": fields["instance id"],
                    "problem_code": code.split()[0] if code else "unknown",
                    "problem": match.group(0) if match else "",
                    "status": fields.get("status", ""),
                }
            )
        block = []
    return devices


# -- the checks (each one only ever queries) ------------------------------------


def _winget_outdated() -> dict[str, Any]:
    """Installed winget packages that have an update available."""
    result = _query(["winget", "upgrade", "--include-unknown"])
    if not result["ok"]:
        return {"ok": False, "error": result["error"], "packages": [], "note": ""}
    packages = _parse_winget_upgrade(result["output"])
    note = ""
    if not packages and "agreement" in result["output"].lower():
        note = "winget is waiting for source agreements: run winget once in a terminal to accept them."
    return {"ok": True, "error": "", "packages": packages, "note": note}


def _store_outdated() -> dict[str, Any]:
    """Microsoft Store apps with updates available."""
    result = _query(["winget", "upgrade", "--source", "msstore"])
    if not result["ok"]:
        return {
            "ok": False,
            "error": result["error"],
            "needs_signin": False,
            "packages": [],
            "note": "",
        }
    parsed = _parse_store_upgrade(result["output"])
    note = ""
    if not parsed["needs_signin"] and not parsed["packages"]:
        lower = result["output"].lower()
        if "agreement" in lower:
            note = "winget is waiting for source agreements: run winget once in a terminal to accept them."
    return {
        "ok": True,
        "error": "",
        "needs_signin": parsed["needs_signin"],
        "packages": parsed["packages"],
        "note": note,
    }


def _problem_devices() -> dict[str, Any]:
    """Devices whose driver reports a problem. Report-only: nothing is installed."""
    result = _query(["pnputil", "/enum-devices", "/problem"])
    if not result["ok"]:
        return {"ok": False, "error": result["error"], "devices": []}
    return {
        "ok": True,
        "error": "",
        "devices": _parse_pnputil_problem(result["output"]),
    }


def _pending_windows_updates() -> dict[str, Any]:
    """Pending Windows updates, from the local Windows Update database."""
    if sys.platform != "win32":
        return {
            "ok": False,
            "error": "the Windows Update search only runs on Windows.",
            "count": 0,
            "updates": [],
        }
    try:
        updates = _com_pending_updates()
    except OSError as exc:
        return {"ok": False, "error": str(exc), "count": 0, "updates": []}
    return {"ok": True, "error": "", "count": len(updates), "updates": updates[:10]}


# Minimal late-bound COM (IDispatch) bridge for the Windows Update search.
# comtypes is not a dependency of this project, so this uses ctypes only.
_VT_I4, _VT_BSTR, _VT_DISPATCH, _VT_BOOL = 3, 8, 9, 11
_DISPATCH_METHOD, _DISPATCH_PROPERTYGET, _DISPATCH_PROPERTYPUT = 1, 2, 4
_DISPID_PROPERTYPUT = -3
_COINIT_APARTMENTTHREADED = 0x2
_CLSCTX_LOCAL_SERVER = 0x4
_IID_IDISPATCH = "00020400-0000-0000-C000-000000000046"
# A COM call is stdcall on Windows and plain cdecl elsewhere, where this module
# still imports (the checks themselves only run on Windows).
_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)


class _GUID(ctypes.Structure):
    """A COM GUID, in the shape Windows reads it from memory."""

    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def parse(cls, text: str) -> _GUID:
        one, two, three, four, five = text.strip("{}").split("-")
        tail = bytes.fromhex(four + five)
        return cls(
            int(one, 16), int(two, 16), int(three, 16), (ctypes.c_ubyte * 8)(*tail)
        )


class _VARIANTVALUE(ctypes.Union):
    _fields_ = [
        ("lVal", ctypes.c_long),
        ("boolVal", ctypes.c_short),
        ("bstrVal", ctypes.c_void_p),
        ("pdispVal", ctypes.c_void_p),
        ("llVal", ctypes.c_longlong),
    ]


class _VARIANT(ctypes.Structure):
    """Just enough of a VARIANT for IDispatch: BSTR, int, bool and object results."""

    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("value", _VARIANTVALUE),
    ]


class _DISPPARAMS(ctypes.Structure):
    _fields_ = [
        ("rgvarg", ctypes.POINTER(_VARIANT)),
        ("rgdispidNamedArgs", ctypes.POINTER(ctypes.c_long)),
        ("cArgs", ctypes.c_uint),
        ("cNamedArgs", ctypes.c_uint),
    ]


class _EXCEPINFO(ctypes.Structure):
    _fields_ = [
        ("wCode", ctypes.c_ushort),
        ("wReserved", ctypes.c_ushort),
        ("bstrSource", ctypes.c_void_p),
        ("bstrDescription", ctypes.c_void_p),
        ("bstrHelpFile", ctypes.c_void_p),
        ("dwHelpContext", ctypes.c_uint32),
        ("pvReserved", ctypes.c_void_p),
        ("pfnDeferredFillIn", ctypes.c_void_p),
        ("scode", ctypes.c_long),
    ]


_IID_NULL = _GUID()


def _refused(hr: int, what: str) -> OSError:
    return OSError(f"{what} failed: Windows said 0x{int(hr) & 0xFFFFFFFF:08X}")


def _ole32():
    dll = ctypes.WinDLL("ole32", use_last_error=True)
    dll.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    dll.CoInitializeEx.restype = ctypes.c_long
    dll.CoUninitialize.argtypes = []
    dll.CoUninitialize.restype = None
    dll.CLSIDFromProgID.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(_GUID)]
    dll.CLSIDFromProgID.restype = ctypes.c_long
    dll.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    dll.CoCreateInstance.restype = ctypes.c_long
    return dll


def _oleaut32():
    dll = ctypes.WinDLL("oleaut32")
    dll.SysAllocString.argtypes = [ctypes.c_wchar_p]
    dll.SysAllocString.restype = ctypes.c_void_p
    dll.VariantClear.argtypes = [ctypes.POINTER(_VARIANT)]
    dll.VariantClear.restype = ctypes.c_long
    return dll


def _slot(ptr: int, index: int, restype, *argtypes):
    """The callable at `index` of the COM interface `ptr`'s vtable."""
    table = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    if not table:
        raise OSError("Windows returned no COM interface")
    return _WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(table[index])


def _release(ptr: int) -> None:
    if ptr:
        _slot(ptr, 2, ctypes.c_ulong)(ptr)


def _variant(value: Any) -> _VARIANT:
    variant = _VARIANT()
    if isinstance(value, bool):
        variant.vt = _VT_BOOL
        variant.value.boolVal = -1 if value else 0
    elif isinstance(value, int):
        variant.vt = _VT_I4
        variant.value.lVal = value
    else:
        variant.vt = _VT_BSTR
        variant.value.bstrVal = _oleaut32().SysAllocString(str(value))
    return variant


def _dispid(ptr: int, name: str) -> int:
    dispid = ctypes.c_long()
    names = (ctypes.c_wchar_p * 1)(name)
    call = _slot(
        ptr,
        5,
        ctypes.c_long,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_wchar_p),
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.POINTER(ctypes.c_long),
    )
    hr = call(ptr, ctypes.byref(_IID_NULL), names, 1, 0, ctypes.byref(dispid))
    if hr < 0:
        raise _refused(hr, f"COM lookup of {name}")
    return dispid.value


def _invoke(ptr: int, name: str, *args: Any, flags: int = _DISPATCH_METHOD) -> _VARIANT:
    """Call `name` on an IDispatch with string/int arguments; return the VARIANT."""
    dispid = _dispid(ptr, name)
    values = [_variant(arg) for arg in reversed(args)]
    array = (_VARIANT * max(1, len(values)))(*values)
    named = (ctypes.c_long * 1)(_DISPID_PROPERTYPUT)
    params = _DISPPARAMS(
        array if values else None,
        named if flags & _DISPATCH_PROPERTYPUT else None,
        len(values),
        1 if flags & _DISPATCH_PROPERTYPUT else 0,
    )
    result = _VARIANT()
    exception = _EXCEPINFO()
    argument_error = ctypes.c_uint()
    call = _slot(
        ptr,
        6,
        ctypes.c_long,
        ctypes.c_long,
        ctypes.POINTER(_GUID),
        ctypes.c_uint,
        ctypes.c_ushort,
        ctypes.POINTER(_DISPPARAMS),
        ctypes.POINTER(_VARIANT),
        ctypes.POINTER(_EXCEPINFO),
        ctypes.POINTER(ctypes.c_uint),
    )
    hr = call(
        ptr,
        dispid,
        ctypes.byref(_IID_NULL),
        0,
        flags,
        ctypes.byref(params),
        ctypes.byref(result),
        ctypes.byref(exception),
        ctypes.byref(argument_error),
    )
    for value in values:  # the BSTR arguments we allocated are ours to free
        _oleaut32().VariantClear(ctypes.byref(value))
    if hr < 0:
        raise _refused(hr, f"COM {name}")
    return result


def _as_object(variant: _VARIANT) -> int:
    if variant.vt != _VT_DISPATCH or not variant.value.pdispVal:
        raise OSError(f"COM returned type {variant.vt}, not an object")
    return variant.value.pdispVal  # ownership moves to the caller: Release it


def _as_text(variant: _VARIANT) -> str:
    if variant.vt != _VT_BSTR or not variant.value.bstrVal:
        return ""
    text = ctypes.wstring_at(variant.value.bstrVal)
    _oleaut32().VariantClear(ctypes.byref(variant))
    return text


def _as_int(variant: _VARIANT) -> int:
    return int(variant.value.lVal)


def _com_pending_updates() -> list[dict[str, str]]:
    """Titles of the pending software updates, from Microsoft.Update.Session."""
    ole32 = _ole32()
    hr = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
    initialized = hr >= 0
    session = searcher = found = collection = 0
    try:
        clsid = _GUID()
        hr = ole32.CLSIDFromProgID("Microsoft.Update.Session", ctypes.byref(clsid))
        if hr < 0:
            raise _refused(hr, "CLSIDFromProgID(Microsoft.Update.Session)")
        pointer = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid),
            None,
            _CLSCTX_LOCAL_SERVER,
            ctypes.byref(_GUID.parse(_IID_IDISPATCH)),
            ctypes.byref(pointer),
        )
        if hr < 0:
            raise _refused(hr, "CoCreateInstance(Microsoft.Update.Session)")
        session = pointer.value
        searcher = _as_object(_invoke(session, "CreateUpdateSearcher"))
        # Offline: read the local update database instead of contacting Windows Update.
        _invoke(searcher, "Online", False, flags=_DISPATCH_PROPERTYPUT)
        found = _as_object(
            _invoke(searcher, "Search", "IsInstalled=0 and Type='Software'")
        )
        collection = _as_object(_invoke(found, "Updates", flags=_DISPATCH_PROPERTYGET))
        count = _as_int(_invoke(collection, "Count", flags=_DISPATCH_PROPERTYGET))
        updates: list[dict[str, str]] = []
        for index in range(count):
            item = _as_object(
                _invoke(
                    collection,
                    "Item",
                    index,
                    flags=_DISPATCH_METHOD | _DISPATCH_PROPERTYGET,
                )
            )
            try:
                title = _as_text(_invoke(item, "Title", flags=_DISPATCH_PROPERTYGET))
            finally:
                _release(item)
            if title:
                updates.append({"title": title})
        return updates
    finally:
        for interface in (collection, found, searcher, session):
            _release(interface)
        if initialized:
            ole32.CoUninitialize()


def _maintenance_summary() -> str:
    """Short report of every read-only maintenance check."""
    parts: list[str] = []

    winget = _winget_outdated()
    if not winget["ok"]:
        parts.append(f"winget: {winget['error']}")
    elif winget["packages"]:
        parts.append(f"winget: {len(winget['packages'])} package(s) can be updated")
    else:
        parts.append("winget: all packages up to date")

    store = _store_outdated()
    if not store["ok"]:
        parts.append(f"Store apps: {store['error']}")
    elif store["needs_signin"]:
        parts.append("Store apps: sign-in to the Microsoft Store is needed to check")
    elif store["packages"]:
        parts.append(f"Store apps: {len(store['packages'])} app(s) can be updated")
    else:
        parts.append("Store apps: up to date (or none installed)")

    updates = _pending_windows_updates()
    if not updates["ok"]:
        parts.append(f"Windows updates: {updates['error']}")
    elif updates["count"]:
        parts.append(f"Windows updates: {updates['count']} pending")
    else:
        parts.append("Windows updates: none pending")

    drivers = _problem_devices()
    if not drivers["ok"]:
        parts.append(f"Devices: {drivers['error']}")
    elif drivers["devices"]:
        parts.append(f"Devices: {len(drivers['devices'])} with a driver problem")
    else:
        parts.append("Devices: no driver problems reported")

    parts.append("Nothing was installed or changed; driver issues are report-only.")
    return "\n".join(parts)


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
        hit = lnks.get(key)
        if _LINUX and hit is None and key:
            # Whole words only: "word" must not open a password manager.
            word = re.compile(rf"(?<!\w){re.escape(key)}(?!\w)")
            names = [n for n in _LINUX_ALIASES.get(key, ()) if n in lnks]
            names += sorted(filter(word.search, lnks), key=len)
            hit = lnks[names[0]] if names else None
        elif hit is None and not _LINUX:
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

    if name == "outdated_winget_packages":
        report = _winget_outdated()
        if not report["ok"]:
            return report["error"]
        if not report["packages"]:
            return report["note"] or "All winget packages are up to date."
        lines = [
            f"- {p['name']} ({p['id']}): {p['version'] or '?'} -> {p['available']}"
            for p in report["packages"]
        ]
        text = f"{len(lines)} winget package(s) can be updated:\n" + "\n".join(lines)
        return f"{text}\n{report['note']}" if report["note"] else text

    if name == "outdated_store_apps":
        report = _store_outdated()
        if not report["ok"]:
            return report["error"]
        if report["needs_signin"]:
            return (
                "Microsoft Store sign-in is required to check Store app updates. "
                "I never sign in for you: open the Store, sign in, then ask again."
            )
        if not report["packages"]:
            return (
                report["note"]
                or "All Microsoft Store apps are up to date (or none are installed)."
            )
        lines = [
            f"- {p['name']} ({p['id']}): {p['version'] or '?'} -> {p['available']}"
            for p in report["packages"]
        ]
        text = f"{len(lines)} Store app(s) can be updated:\n" + "\n".join(lines)
        return f"{text}\n{report['note']}" if report["note"] else text

    if name == "pending_windows_updates":
        report = _pending_windows_updates()
        if not report["ok"]:
            return f"Could not check Windows updates: {report['error']}"
        if not report["count"]:
            return "No pending Windows updates."
        lines = [f"- {u['title']}" for u in report["updates"]]
        extra = (
            f"\n(+{report['count'] - len(lines)} more)"
            if report["count"] > len(lines)
            else ""
        )
        return (
            f"{report['count']} pending Windows update(s):\n" + "\n".join(lines) + extra
        )

    if name == "driver_problem_report":
        report = _problem_devices()
        if not report["ok"]:
            return report["error"]
        if not report["devices"]:
            return "No devices report a driver problem."
        lines = [
            f"- {d['description'] or d['instance_id']} (problem {d['problem_code']}"
            f"{', ' + d['problem'] if d['problem'] else ''})"
            for d in report["devices"]
        ]
        return (
            f"{len(lines)} device(s) report a driver problem:\n"
            + "\n".join(lines)
            + "\nThis is report-only: I never install or update drivers."
        )

    if name == "pc_maintenance_summary":
        return _maintenance_summary()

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
