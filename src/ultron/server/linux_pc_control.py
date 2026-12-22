"""Ultron PC control (Linux / Debian + KDE Plasma + X11) -- prototype backend.

Drop-in shape mirrors ``ultron.server.pc_control`` and the media/brightness/
lock/clipboard slice of ``ultron.server.assistant_tools``:

    TOOLS, NAMES, run(name, args, said), execute(action, args)

``run`` returns a result, or ``{"confirm": text, "action": ..., "args": ...}``
for anything destructive/outbound; the brain holds it and calls ``execute``
only after the user's clear yes (same safety model as upstream).

Design: every external command is built by a pure ``cmd_*`` function that
returns an argv list (no shell, ever). Execution goes through one injectable
runner, so command construction is unit-testable headless and nothing here
touches a real session unless ``run``/``execute`` are actually called on a
desktop. Tool availability is probed with ``shutil.which`` at call time and
each feature degrades to a clear message when its tool is missing.

Debian packages: wireplumber (wpctl) or pulseaudio-utils (pactl),
brightnessctl, playerctl, xclip or xsel, xdotool, procps, systemd (loginctl),
libglib2.0-bin (gtk-launch) or dex. Screenshot: python3-mss (pip ``mss``)
or spectacle (KDE) / maim.
"""

from __future__ import annotations

import configparser
import os
import re
import shutil
import subprocess
import time  # frente07:imports
import unicodedata
from urllib.parse import quote as _url_quote
from pathlib import Path
from typing import Any, Callable, Sequence

# --------------------------------------------------------------------------
# Tool schemas (same names/args as upstream pc_control + assistant_tools)
# --------------------------------------------------------------------------


def _fn(name: str, description: str, props: dict | None = None,
        required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": props or {},
                "required": required or [],
            },
        },
    }


_S = {"type": "string"}
_I = {"type": "integer"}
_B = {"type": "boolean"}

TOOLS = [
    _fn("open_app",
        "Open/launch an app on the user's PC by name (e.g. Chrome, Dolphin, "
        "Konsole, Spotify, Calculator, System Settings).",
        {"name": _S}, ["name"]),
    _fn("open_website",
        "Open a website or web search in the user's browser by name, URL "
        "or search text (e.g. YouTube, github.com, 'lo-fi' on YouTube). "
        "Instant, no clicking needed.",
        {"url_or_search": _S}, ["url_or_search"]),
    _fn("close_app",
        "Close a running app by name (asks the user to confirm first; "
        "unsaved work may be lost).",
        {"name": _S}, ["name"]),
    _fn("system_status",
        "Current CPU, RAM and disk usage plus the apps using the most memory."),
    _fn("startup_apps",
        "List apps that start automatically at login (XDG autostart) and "
        "whether each is enabled."),
    _fn("set_startup_app",
        "Enable or disable an app starting at login (asks the user to "
        "confirm first).",
        {"name": _S, "enabled": _B}, ["name", "enabled"]),
]
# NOTE: media_control / set_brightness / read_clipboard / lock_pc are
# deliberately absent: assistant_tools owns those names (clipboard gate +
# untrusted marking) and delegates to this module's run() on Linux.
NAMES = {t["function"]["name"] for t in TOOLS}

# Never offered for closing: killing these breaks the session or Ultron.
_PROTECTED = {
    "systemd", "init", "kwin_x11", "kwin_wayland", "plasmashell", "kded5",
    "kded6", "dbus-daemon", "pipewire", "wireplumber", "pulseaudio",
    "xorg", "sddm", "python", "python3", "node", "uv", "ollama",
    "llama-server", "ultron",
}

# Spoken name -> .desktop id stem / executable candidates (KDE/Debian).
_ALIASES = {
    "chrome": "google-chrome",
    "google chrome": "google-chrome",
    "chromium": "chromium",
    "firefox": "firefox",
    "edge": "microsoft-edge",
    "file explorer": "org.kde.dolphin",
    "files": "org.kde.dolphin",
    "dolphin": "org.kde.dolphin",
    "terminal": "org.kde.konsole",
    "konsole": "org.kde.konsole",
    "calculator": "org.kde.kcalc",
    "calc": "org.kde.kcalc",
    "notepad": "org.kde.kate",
    "text editor": "org.kde.kate",
    "settings": "systemsettings",
    "system settings": "systemsettings",
    "task manager": "org.kde.plasma-systemmonitor",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "spotify": "spotify",
    "screenshot": "org.kde.spectacle",
}

def _is_protected_target(target: str) -> bool:
    """Protected if the target is, contains, or is a substring of a
    protected name: closing "nod"/"ultr"/"plasma" must not reach
    node/ultron/plasmashell through substring matching (review A4)."""
    t = target.strip().lower()
    if not t:
        return True
    return any(t == p or t in p or p in t for p in _PROTECTED)


# --------------------------------------------------------------------------
# Pure command construction (argv lists only -- no shell anywhere)
# --------------------------------------------------------------------------


def _clamp_level(level: Any) -> int:
    try:
        return max(0, min(int(level), 100))
    except (TypeError, ValueError):
        return 0


def cmd_volume_set(level: Any, tool: str = "wpctl") -> list[str]:
    """Absolute volume. wpctl takes a 0.0-1.0 fraction; pactl takes %."""
    pct = _clamp_level(level)
    if tool == "pactl":
        return ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{pct}%"]
    return ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{pct / 100:.2f}"]


def cmd_volume_step(up: bool, tool: str = "wpctl", step_pct: int = 10) -> list[str]:
    sign = "+" if up else "-"
    if tool == "pactl":
        return ["pactl", "set-sink-volume", "@DEFAULT_SINK@",
                f"{sign}{step_pct}%"]
    return ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@",
            f"{step_pct / 100:.2f}{sign}"]


def cmd_mute_toggle(tool: str = "wpctl") -> list[str]:
    if tool == "pactl":
        return ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]
    return ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]


_MEDIA_ACTIONS = {
    "play_pause": "play-pause",
    "play": "play",
    "pause": "pause",
    "next": "next",
    "previous": "previous",
    "stop": "stop",
}


def cmd_media(action: str) -> list[str] | None:
    """MPRIS via playerctl. None for volume/mute (handled separately)."""
    verb = _MEDIA_ACTIONS.get(action)
    return ["playerctl", verb] if verb else None


def cmd_brightness_set(level: Any, tool: str = "brightnessctl",
                       output: str = "") -> list[str]:
    pct = _clamp_level(level)
    if tool == "xrandr":
        # xrandr brightness is a gamma multiplier, not a backlight level;
        # only a fallback for external monitors without DDC/CI.
        return ["xrandr", "--output", output or "eDP-1",
                "--brightness", f"{max(pct, 5) / 100:.2f}"]
    return ["brightnessctl", "set", f"{pct}%"]


def cmd_lock(tool: str = "loginctl") -> list[str]:
    if tool.startswith("qdbus"):
        # KDE screen locker via D-Bus; use the binary actually detected
        # (qdbus6 on Plasma 6, qdbus on 5) -- hardcoding qdbus silently
        # failed the lock on Plasma 6.
        return [tool, "org.freedesktop.ScreenSaver",
                "/org/freedesktop/ScreenSaver", "Lock"]
    return ["loginctl", "lock-session"]


def cmd_clipboard_read(tool: str = "xclip") -> list[str]:
    if tool == "xsel":
        return ["xsel", "--clipboard", "--output"]
    return ["xclip", "-selection", "clipboard", "-o"]


def cmd_clipboard_write(tool: str = "xclip") -> list[str]:
    """Text goes on stdin, never argv (argv is world-readable via /proc)."""
    if tool == "xsel":
        return ["xsel", "--clipboard", "--input"]
    return ["xclip", "-selection", "clipboard", "-i"]


def cmd_screenshot(path: str, tool: str = "spectacle") -> list[str] | None:
    """None means: use the mss Python library instead of a subprocess."""
    if tool == "mss":
        return None
    if tool == "maim":
        return ["maim", "--", path]  # path must not parse as an option
    # spectacle: -b background (no GUI), -n no notification, -o output file
    return ["spectacle", "-b", "-n", "-o", path]


def cmd_launch_desktop(desktop_id: str, tool: str = "gtk-launch") -> list[str]:
    if desktop_id.startswith("-"):
        raise ValueError(f"Recusando id de desktop que parece uma opção, senhor: {desktop_id}")
    if tool == "dex":
        return ["dex", desktop_id]
    return ["gtk-launch", desktop_id]


def cmd_focus_window(window_id: str) -> list[str]:
    # No --sync: it hangs when KWin won't activate the window;
    # verify with getactivewindow instead (see
    # linux_desktop_control.focus).
    return ["xdotool", "windowactivate", window_id]


def cmd_search_windows(title: str) -> list[str]:
    # xdotool --name takes a regex: escape it, or ".*" matches every window.
    return ["xdotool", "search", "--onlyvisible", "--name", re.escape(title)]


# --------------------------------------------------------------------------
# .desktop discovery / autostart (pure parsing, testable with tmp dirs)
# --------------------------------------------------------------------------

_DESKTOP_DIRS = (
    "~/.local/share/applications",
    "/usr/local/share/applications",
    "/usr/share/applications",
    "/var/lib/flatpak/exports/share/applications",
    "~/.local/share/flatpak/exports/share/applications",
)


def parse_desktop_file(path: Path) -> dict[str, Any] | None:
    """Name/Exec/NoDisplay/Hidden from a .desktop file; None if unusable."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(path, encoding="utf-8")
        entry = parser["Desktop Entry"]
    except (OSError, KeyError, configparser.Error):
        return None
    if entry.get("Type", "Application") != "Application":
        return None
    return {
        "id": path.stem,
        "name": entry.get("Name", path.stem),
        "exec": entry.get("Exec", ""),
        "icon": entry.get("Icon", ""),
        "no_display": entry.getboolean("NoDisplay", fallback=False),
        "hidden": entry.getboolean("Hidden", fallback=False),
        "path": path,
    }


def find_apps(dirs: Sequence[str | Path] = _DESKTOP_DIRS) -> dict[str, dict]:
    """Lowercased display name AND desktop-id stem -> entry. First dir wins
    (user entries shadow system ones, per XDG spec)."""
    found: dict[str, dict] = {}
    for raw in dirs:
        root = Path(raw).expanduser()
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*.desktop")):
            entry = parse_desktop_file(path)
            if not entry or entry["hidden"]:
                continue
            found.setdefault(entry["name"].lower(), entry)
            found.setdefault(entry["id"].lower(), entry)
    return found


def match_app(name: str, apps: dict[str, dict]) -> dict | None:
    """Exact alias/name/id first, then whole-word, then shortest substring
    (same spirit as upstream's macOS matching: 'code' -> Code, not CodexBar)."""
    key = re.sub(r"^(the|my)\s+|\s+(browser|app|application|program)$", "",
                 name.lower()).strip()
    if not key:
        return None
    alias = _ALIASES.get(key)
    if alias and alias.lower() in apps:
        return apps[alias.lower()]
    if key in apps:
        return apps[key]
    if alias:  # alias known but not installed under that id: keep looking
        key = alias.lower()
    partial = [e for n, e in apps.items() if key in n]
    if not partial:
        return None
    partial.sort(key=lambda e: (
        not re.search(rf"\b{re.escape(key)}\b", e["name"].lower()),
        len(e["name"])))
    return partial[0]


_AUTOSTART_DIRS = ("~/.config/autostart", "/etc/xdg/autostart")


def autostart_entries(dirs: Sequence[str | Path] = _AUTOSTART_DIRS
                      ) -> list[dict[str, Any]]:
    """XDG autostart entries. A user file shadows a system file with the
    same name; Hidden=true in the user copy means disabled."""
    by_name: dict[str, dict[str, Any]] = {}
    for scope, raw in zip(("user", "system"), dirs):
        root = Path(raw).expanduser()
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*.desktop")):
            entry = parse_desktop_file(path)
            if not entry:
                continue
            if path.name in by_name:
                continue  # user copy already seen wins
            by_name[path.name] = {
                "name": entry["name"],
                "enabled": not entry["hidden"],
                "scope": scope,
                "path": path,
            }
    return sorted(by_name.values(), key=lambda e: e["name"].lower())


def autostart_override_text(original: Path, enabled: bool) -> str:
    """Text for ~/.config/autostart/<same name> toggling Hidden=.

    Pure function: returns the file content; caller writes it. Copying the
    original and flipping Hidden is the XDG-blessed way to disable a
    system autostart entry without root.
    """
    text = original.read_text(encoding="utf-8", errors="replace")
    if not re.search(r"(?mi)^\[Desktop Entry\]\s*$", text):
        raise ValueError(f"{original} não é uma entrada .desktop, senhor; recusando copiar")
    hidden = "false" if enabled else "true"
    if re.search(r"(?mi)^Hidden\s*=.*$", text):
        return re.sub(r"(?mi)^Hidden\s*=.*$", f"Hidden={hidden}", text,
                      count=1)
    # Insert right after the [Desktop Entry] header.
    return re.sub(r"(?mi)^(\[Desktop Entry\]\s*)$",
                  rf"\1\nHidden={hidden}", text, count=1)


# --------------------------------------------------------------------------
# Execution (single injectable runner; tests substitute a fake)
# --------------------------------------------------------------------------

Runner = Callable[..., subprocess.CompletedProcess]


def _default_runner(argv: Sequence[str], **kw: Any) -> subprocess.CompletedProcess:
    return subprocess.run(list(argv), capture_output=True, text=True,
                          timeout=kw.pop("timeout", 10), **kw)


_runner: Runner = _default_runner
_which = shutil.which


def _pick(*tools: str) -> str | None:
    for tool in tools:
        if _which(tool):
            return tool
    return None


def _run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess:
    return _runner(argv, **kw)


def _volume_tool() -> str | None:
    return _pick("wpctl", "pactl")


def _resolve_close_windows(target: str) -> list[dict[str, Any]]:
    """Concrete visible windows whose title literally contains *target*
    (case-insensitive substring on the title text, never a regex, never
    a cmdline). Returns [{id, title, pid}] for the confirmation prompt."""
    if not _which("xdotool"):
        return []
    r = _run(["xdotool", "search", "--onlyvisible", "--name", ".*"])
    ids = [i for i in (r.stdout or "").split() if i.isdigit()]
    want = target.lower()
    out: list[dict[str, Any]] = []
    for wid in ids[:200]:
        title = (_run(["xdotool", "getwindowname", wid]).stdout or "").strip()
        if want not in title.lower():
            continue
        pid = (_run(["xdotool", "getwindowpid", wid]).stdout or "").strip()
        out.append({"id": wid, "title": title,
                    "pid": pid if pid.isdigit() else ""})
    return out


# --------------------------------------------------------------------------
# Tools (called by the brain) -- same contract as upstream
# --------------------------------------------------------------------------



# --------------------------------------------------------------------------
# Sites conhecidos: abrir/pesquisar sem modelo, sem Pilot, sem screenshot.
# "abre o YouTube" era 28 s + erro 500 (caia no modelo e num fallback
# local morto) porque open_website nem existia no backend Linux.
# --------------------------------------------------------------------------

_SITES = {
    "youtube": ("https://www.youtube.com", "YouTube"),
    "google": ("https://www.google.com", "Google"),
    "gmail": ("https://mail.google.com", "Gmail"),
    "whatsapp": ("https://web.whatsapp.com", "WhatsApp Web"),
    "whatsapp web": ("https://web.whatsapp.com", "WhatsApp Web"),
    "instagram": ("https://www.instagram.com", "Instagram"),
    "facebook": ("https://www.facebook.com", "Facebook"),
    "tiktok": ("https://www.tiktok.com", "TikTok"),
    "twitter": ("https://x.com", "X"),
    "x": ("https://x.com", "X"),
    "github": ("https://github.com", "GitHub"),
    "spotify web": ("https://open.spotify.com", "Spotify Web"),
    "netflix": ("https://www.netflix.com", "Netflix"),
    "twitch": ("https://www.twitch.tv", "Twitch"),
    "reddit": ("https://www.reddit.com", "Reddit"),
    "chatgpt": ("https://chatgpt.com", "ChatGPT"),
    "mercado livre": ("https://www.mercadolivre.com.br", "Mercado Livre"),
    "shopee": ("https://shopee.com.br", "Shopee"),
    "amazon": ("https://www.amazon.com.br", "Amazon"),
    "maps": ("https://maps.google.com", "Google Maps"),
    "google maps": ("https://maps.google.com", "Google Maps"),
    "drive": ("https://drive.google.com", "Google Drive"),
    "google drive": ("https://drive.google.com", "Google Drive"),
}

_SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query={}",
    "google": "https://www.google.com/search?q={}",
    "github": "https://github.com/search?q={}",
    "spotify": "https://open.spotify.com/search/{}",
    "mercado livre": "https://lista.mercadolivre.com.br/{}",
    "shopee": "https://shopee.com.br/search?keyword={}",
    "amazon": "https://www.amazon.com.br/s?k={}",
    "tiktok": "https://www.tiktok.com/search?q={}",
    "instagram": "https://www.instagram.com/explore/search/keyword/?q={}",
}

_SITE_ALT = "|".join(sorted((re.escape(k) for k in _SITES), key=len, reverse=True))
_OPEN_SITE = re.compile(
    r"^(?:abre|abrir|abra|vai|entra|acessa|acessar|open|go to)\s+"
    r"(?:pro\s+|pra\s+|para\s+o\s+|para\s+a\s+|no\s+|na\s+|o\s+|a\s+)?"
    rf"({_SITE_ALT})(?:\s+(?:pra mim|para mim|por favor))?[.!?]*$",
    re.I,
)
_SEARCH_SITE = re.compile(
    r"^(?:pesquisa|pesquisar|busca|buscar|procura|procurar|search)\s+"
    r"(?:por\s+)?(.+?)\s+(?:no|na|em)\s+"
    rf"({_SITE_ALT}|internet)[.!?]*$",
    re.I,
)
_SEARCH_SITE_FIRST = re.compile(
    rf"^(?:pesquisa|pesquisar|busca|buscar|procura|procurar)\s+(?:no|na)\s+({_SITE_ALT})\s+(?:por\s+)?(.+?)[.!?]*$",
    re.I,
)
_PLAY_YOUTUBE = re.compile(
    r"^(?:toca|tocar|coloca|bota|assistir|assiste|play)\s+(.+?)\s+no\s+youtube[.!?]*$",
    re.I,
)
_OPEN_DOMAIN = re.compile(
    r"^(?:abre|abrir|abra|vai|entra|acessa|open|go to)\s+"
    r"(?:pro\s+|pra\s+|no\s+|na\s+|o\s+|a\s+)?"
    r"((?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?)[.!?]*$",
    re.I,
)
_GOOGLE_SEARCH = re.compile(
    r"^(?:pesquisa|pesquisar|busca|buscar|procura|procurar|google)\s+"
    r"(?:por\s+)?(.+?)(?:\s+(?:no google|na internet|no navegador))?[.!?]*$",
    re.I,
)


def _search_url(site: str, query: str) -> str:
    from urllib.parse import quote_plus

    tpl = _SEARCH_URLS.get(site, _SEARCH_URLS["google"])
    return tpl.format(quote_plus(query.strip()))


def site_command(said: str) -> tuple[str, str] | None:
    """(url, rotulo) se o comando e abrir/pesquisar site conhecido.

    Deterministico: nenhum modelo, nenhuma rodada de Pilot, nenhum
    screenshot. None = nao e comando de site, segue o fluxo normal.
    """
    text = (said or "").strip()
    if not text or len(text) > 200:
        return None
    if m := _PLAY_YOUTUBE.match(text):
        q = m[1].strip(" \"'")
        return _search_url("youtube", q), f"“{q}” no YouTube"
    if m := _SEARCH_SITE.match(text):
        site = m[2].lower()
        q = m[1].strip(" \"'")
        if site == "internet":
            site = "google"
        return _search_url(site, q), f"“{q}” no {_SITES.get(site, ('', site.title()))[1]}"
    if m := _SEARCH_SITE_FIRST.match(text):
        site = m[1].lower()
        q = m[2].strip(" \"'")
        return _search_url(site, q), f"“{q}” no {_SITES[site][1]}"
    if m := _OPEN_SITE.match(text):
        url, label = _SITES[m[1].lower()]
        return url, label
    if m := _OPEN_DOMAIN.match(text):
        raw = m[1]
        url = raw if raw.startswith(("http://", "https://")) else f"https://{raw}"
        return url, raw.removeprefix("https://").removeprefix("http://")
    if m := _GOOGLE_SEARCH.match(text):
        q = m[1].strip(" \"'")
        # "busca lo-fi no Spotify" ja foi tratado; aqui so Google explicito
        # ou generico curto sem outro destino nomeado.
        if q and not re.search(r"\bno\s+\w+$", q, re.I):
            return _search_url("google", q), f"“{q}” no Google"
    return None


def _open_url(url: str) -> bool:
    tool = _pick("xdg-open", "gio")
    if not tool:
        return False
    argv = [tool, url] if tool == "xdg-open" else [tool, "open", url]
    subprocess.Popen(argv, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if name == "open_app":
        target = str(args.get("name", "")).strip()
        apps = find_apps()
        entry = match_app(target, apps)
        if entry is None:
            return f"Não encontrei um aplicativo chamado {target} neste PC, senhor."
        tool = _pick("gtk-launch", "dex")
        if tool:
            argv = (cmd_launch_desktop(str(entry["path"]), "dex")
                    if tool == "dex"
                    else cmd_launch_desktop(entry["id"], "gtk-launch"))
            subprocess.Popen(argv, start_new_session=True,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        elif entry["exec"]:
            # Last resort: strip %f/%u field codes and exec directly.
            argv = [a for a in entry["exec"].split()
                    if not re.fullmatch(r"%[fFuUdDnNickvm]", a)]
            subprocess.Popen(argv, start_new_session=True,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        else:
            return f"Encontrei {entry['name']}, senhor, mas não há como abri-lo."
        return f"Abri {entry['name']}, senhor."

    if name == "open_website":
        raw = str(args.get("url_or_search", "")).strip()[:300]
        if not raw:
            return "Nada para abrir, senhor."
        _is_url = raw.startswith(("http://", "https://")) or bool(
            re.fullmatch(r"[\w-]+(?:\.[\w-]+)+(?:/\S*)?", raw))
        hit = None if _is_url else (site_command(raw) or site_command(f"abre {raw}"))
        if hit:
            url, label = hit
            return (f"Abri {label}, senhor." if _open_url(url)
                    else "Não achei o xdg-open pra abrir o site, senhor.")
        if re.fullmatch(r"(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?", raw):
            url = raw if raw.startswith(("http://", "https://")) else f"https://{raw}"
            from urllib.parse import urlparse

            host = (urlparse(url).hostname or "").lower()
            base = host.removeprefix("www.")
            if base.split(".")[0] in (said or "").lower() or base in (said or "").lower() or "search" in url or "results" in url:
                _lbl = f"a busca no {base}" if ("search" in url or "results" in url) else base
                return (f"Abri {_lbl}, senhor." if _open_url(url)
                        else "Não achei o xdg-open pra abrir o site, senhor.")
            # Host nao nomeado pelo usuario: pode ser injecao via tela/modelo.
            return {"confirm": f"Vou abrir {host}. Diga sim para abrir, ou cancele.",
                    "action": "open_url", "args": {"url": url}}
        url = _search_url("google", raw)
        return (f"Pesquisando no Google por {raw}, senhor." if _open_url(url)
                else "Não achei o xdg-open pra abrir o site, senhor.")

    if name == "close_app":
        target = str(args.get("name", "")).strip()
        if _is_protected_target(target):
            return (f"{target} é um aplicativo protegido do sistema, senhor; não vou fechar.")
        windows = _resolve_close_windows(target)
        if windows:
            listing = "; ".join(
                f"\u201c{w['title']}\u201d (pid {w['pid']})" if w["pid"]
                else f"\u201c{w['title']}\u201d" for w in windows)
            confirm = (f"Vou close {len(windows)} window(s): "
                       f"{listing}. Unsaved work there may be lost. "
                       "Diga sim para close them, ou cancele.")
        else:
            confirm = (f"I found no open window matching {target}. I'm "
                       f"about to stop the process named exactly "
                       f"\u201c{target.lower()}\u201d if it is running. "
                       "Diga sim, ou cancele.")
        return {
            "confirm": confirm,
            "action": "close_app",
            "args": {"name": target,
                     "window_ids": [w["id"] for w in windows]},
        }

    if name == "system_status":
        return _system_status()

    if name == "startup_apps":
        return {"startup_apps": [
            {"name": e["name"], "enabled": e["enabled"], "scope": e["scope"]}
            for e in autostart_entries()]}

    if name == "set_startup_app":
        target = str(args.get("name", "")).strip().lower()
        enable = bool(args.get("enabled"))
        entries = autostart_entries()
        exact = [e for e in entries if e["name"].lower() == target]
        partial = [e for e in entries if target and target in e["name"].lower()]
        hit = exact[0] if exact else (partial[0] if len(partial) == 1 else None)
        if hit is None:
            if len(partial) > 1:
                names = ", ".join(e["name"] for e in partial)
                return f"Vários aplicativos de inicialização correspondem a {target}, senhor: {names}. Qual deles?"
            return f"Nenhum aplicativo de inicialização corresponde a {target}, senhor."
        verb = "ativar" if enable else "desativar"
        return {
            "confirm": f"Vou {verb} {hit['name']} starting at "
                       "login. Diga sim para confirm, ou cancele.",
            "action": "set_startup",
            # Name only: execute() re-resolves the path itself and never
            # trusts a caller-supplied path (review A5).
            "args": {"name": hit["name"], "enabled": enable},
        }

    if name == "media_control":
        return _media_control(args)

    if name == "set_brightness":
        level = _clamp_level(args.get("level"))
        tool = _pick("brightnessctl", "xrandr")
        if not tool:
            return "Esta tela não permite controlar o brilho, senhor."
        r = _run(cmd_brightness_set(level, tool))
        return (f"Brilho ajustado para {level}%, senhor." if r.returncode == 0
                else "Esta tela não permite controlar o brilho, senhor.")

    if name == "read_clipboard":
        # Normally assistant_tools owns this name and applies this gate
        # before delegating; repeat it here so no dispatch order can ever
        # read the clipboard unasked or unmarked (review C2).
        if not re.search(
                r"\b(clipboard|copied|copy|paste|copiado|copiei|colar|"
                r"area de transferencia)\b", said or "", re.I):
            return "Só leio a área de transferência quando o senhor pergunta sobre o que copiou."
        text = read_clipboard_text()
        return {"untrusted": "a área de transferência",
                "data": text or "(a área de transferência não tem texto)"}

    if name == "lock_pc":
        tool = _pick("loginctl", "qdbus6", "qdbus")
        if not tool:
            return "Não consegui bloquear o PC, senhor (loginctl não encontrado)."
        _run(cmd_lock(tool))
        return "PC bloqueado, senhor."

    return f"Não conheço a ferramenta de PC {name}, senhor."


def read_clipboard_text() -> str:
    """Raw clipboard text (max 4000 chars). Callers MUST apply the
    user-asked gate + untrusted marking (assistant_tools does)."""
    tool = _pick("xclip", "xsel")
    if not tool:
        return ""
    r = _run(cmd_clipboard_read(tool))
    return (r.stdout or "").strip()[:4000]



# --------------------------------------------------------------------------
# frente07: deterministic media state (playerctl / pactl) + Spotify search
# --------------------------------------------------------------------------
# The brain used to guess "what's playing" from the AT-SPI tree and had no
# way to read the volume at all. Everything below reads the real MPRIS /
# PulseAudio state and answers in pt-BR; search results are verified
# against playerctl metadata before Ultron claims anything is playing.

_sleep = time.sleep  # injectable for tests
_NP_SEP = "\x1f"  # unit separator: cannot appear in artist/title text
_NP_FORMAT = "{{artist}}" + _NP_SEP + "{{title}}" + _NP_SEP + "{{album}}"
_SEARCH_POLL_TRIES = 5
_SEARCH_POLL_S = 0.8


def cmd_player_status(player: str) -> list[str]:
    return ["playerctl", "-p", player, "status"]


def cmd_now_playing(player: str) -> list[str]:
    return ["playerctl", "-p", player, "metadata", "--format", _NP_FORMAT]


def cmd_volume_get(tool: str = "pactl") -> list[str]:
    if tool == "pactl":
        return ["pactl", "get-sink-volume", "@DEFAULT_SINK@"]
    return ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]


def cmd_mute_get(tool: str = "pactl") -> list[str]:
    return ["pactl", "get-sink-mute", "@DEFAULT_SINK@"]


def cmd_spotify_search(query: str) -> list[str]:
    return ["xdg-open", "spotify:search:" + _url_quote(query)]


def cmd_focus_class(wm_class: str) -> list[str]:
    # xdotool --class takes a regex; Spotify's WM_CLASS is "Spotify".
    return ["xdotool", "search", "--onlyvisible", "--class", wm_class]


def parse_pactl_volume(text: str) -> int | None:
    """`Volume: front-left: 26214 /  40% / -23.88 dB, front-right: ...`
    -> mean of the channel percents on the Volume line (boost >100 kept)."""
    for line in (text or "").splitlines():
        if "Volume:" in line:
            pcts = [int(p) for p in re.findall(r"(\d{1,3})%", line)]
            if pcts:
                return round(sum(pcts) / len(pcts))
    return None


def parse_pactl_mute(text: str) -> bool | None:
    m = re.search(r"Mute:\s*(yes|no)", text or "", re.I)
    return m[1].lower() == "yes" if m else None


def parse_wpctl_volume(text: str) -> tuple[int, bool] | None:
    """`Volume: 0.40` / `Volume: 0.40 [MUTED]` -> (40, muted)."""
    m = re.search(r"Volume:\s*([0-9]*\.?[0-9]+)", text or "")
    if not m:
        return None
    return round(float(m[1]) * 100), "[MUTED]" in (text or "")


def get_volume() -> dict[str, Any] | None:
    """Real sink volume. pactl first (the documented read path), wpctl
    fallback. None when neither tool answers."""
    if _which("pactl"):
        r = _run(cmd_volume_get("pactl"))
        pct = parse_pactl_volume(r.stdout or "") if r.returncode == 0 else None
        if pct is not None:
            muted = parse_pactl_mute(
                _run(cmd_mute_get("pactl")).stdout or "")
            return {"pct": pct, "muted": bool(muted), "tool": "pactl"}
    if _which("wpctl"):
        r = _run(cmd_volume_get("wpctl"))
        got = parse_wpctl_volume(r.stdout or "") if r.returncode == 0 else None
        if got is not None:
            return {"pct": got[0], "muted": got[1], "tool": "wpctl"}
    return None


def format_volume_pt(vol: dict[str, Any] | None) -> str:
    if not vol:
        return ("Não consegui ler o volume (pactl/wpctl não respondeu).")
    if vol.get("muted"):
        return f"O volume tá em {vol['pct']}%, mas tá no mudo."
    return f"O volume tá em {vol['pct']}%."


def parse_now_playing(status: str, metadata: str,
                      player: str = "") -> dict[str, Any]:
    parts = (metadata or "").strip().split(_NP_SEP)
    parts += [""] * (3 - len(parts))
    return {
        "player": player,
        "status": (status or "").strip().lower(),  # playing|paused|stopped
        "artist": parts[0].strip(),
        "title": parts[1].strip(),
        "album": parts[2].strip(),
    }


def _player_info(player: str) -> dict[str, Any] | None:
    r = _run(cmd_player_status(player))
    if r.returncode != 0:
        return None
    meta = _run(cmd_now_playing(player))
    return parse_now_playing(r.stdout or "",
                             meta.stdout if meta.returncode == 0 else "",
                             player)


def now_playing() -> dict[str, Any] | None:
    """Best current player: a Playing one (Spotify wins ties), else a
    Paused one, else None. {'status': 'unavailable'} = no playerctl."""
    if not _which("playerctl"):
        return {"status": "unavailable", "player": "", "artist": "",
                "title": "", "album": ""}
    r = _run(["playerctl", "-l"])
    players = [p.strip() for p in (r.stdout or "").splitlines() if p.strip()] \
        if r.returncode == 0 else []
    infos = [i for i in (_player_info(p) for p in players) if i]
    for wanted in ("playing", "paused"):
        hits = [i for i in infos if i["status"] == wanted]
        if hits:
            hits.sort(key=lambda i: "spotify" not in i["player"].lower())
            return hits[0]
    return None


def format_now_playing_pt(info: dict[str, Any] | None) -> str:
    if info and info.get("status") == "unavailable":
        return "Não consigo ver o que tá tocando: o playerctl não tá instalado."
    if not info or not info.get("title"):
        return "Não tem nada tocando agora."
    what = f"“{info['title']}”"
    if info.get("artist"):
        what += f", de {info['artist']}"
    if info["status"] == "playing":
        return f"Tá tocando {what}."
    if info["status"] == "paused":
        return f"Tá pausado em {what}."
    return f"O último som foi {what}."


def _fold(text: str) -> str:
    """Lowercase, strip accents/punctuation: 'Evidências!' -> 'evidencias'."""
    folded = unicodedata.normalize("NFKD", text or "")
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", " ", folded.lower()).strip()


_QUERY_STOP = {"a", "o", "de", "da", "do", "e", "the", "playlist",
               "musica", "som", "feat", "ft"}


def _matches_query(info: dict[str, Any] | None, query: str) -> bool:
    """True when most significant query words appear in artist+title+album."""
    if not info or not info.get("title"):
        return False
    tokens = [t for t in _fold(query).split()
              if len(t) >= 3 and t not in _QUERY_STOP]
    if not tokens:
        return False
    haystack = _fold(f"{info.get('artist', '')} {info['title']} "
                     f"{info.get('album', '')}")
    hits = sum(1 for t in tokens if t in haystack)
    return hits / len(tokens) >= 0.6


def _track_key(info: dict[str, Any] | None) -> tuple[str, str]:
    if not info:
        return ("", "")
    return (_fold(info.get("artist", "")), _fold(info.get("title", "")))


def _focus_spotify() -> bool:
    if not _which("xdotool"):
        return False
    r = _run(cmd_focus_class("[Ss]potify"))
    ids = [i for i in (r.stdout or "").split() if i.isdigit()]
    if not ids:
        return False
    return _run(cmd_focus_window(ids[0])).returncode == 0


def _spotify_search_once(query: str) -> None:
    """Focus Spotify, Ctrl+L, type the query (stdin, never argv), Enter."""
    _focus_spotify()
    if not _which("xdotool"):
        return
    _run(["xdotool", "key", "--clearmodifiers", "ctrl+l"])
    _sleep(0.3)
    _run(["xdotool", "type", "--clearmodifiers", "--delay", "8",
          "--file", "-"], input=query)
    _sleep(0.3)
    _run(["xdotool", "key", "--clearmodifiers", "Return"])


def _verify_playing(query: str, kind: str,
                    before: dict[str, Any] | None) -> dict[str, Any] | None:
    """Poll playerctl until the requested thing is verifiably playing.
    Song: metadata must match the query. Playlist: metadata matches OR
    the track changed vs before (MPRIS album is the album, not the
    playlist name, so a changed playing track is the honest signal)."""
    for _ in range(_SEARCH_POLL_TRIES):
        _sleep(_SEARCH_POLL_S)
        info = now_playing()
        if not info or info.get("status") != "playing" or not info.get("title"):
            continue
        if _matches_query(info, query):
            return info
        if kind == "playlist" and _track_key(info) != _track_key(before):
            return info
    return None


def spotify_search_and_play(query: str, kind: str = "song") -> str:
    """Search Spotify for a song/playlist and play it, verified.
    Returns a pt-BR sentence that only claims what playerctl confirmed."""
    query = re.sub(r"\s+", " ", str(query or "")).strip()[:120]
    kind = "playlist" if str(kind).lower() == "playlist" else "song"
    if len(query) < 2:
        return "Me diz o nome da música ou da playlist que eu coloco pra tocar."
    before = now_playing()
    if before and before.get("status") == "unavailable":
        return format_now_playing_pt(before)
    if before and before.get("status") == "playing" \
            and _matches_query(before, query):
        return f"Já tá tocando: {format_now_playing_pt(before)[len('Tá tocando '):]}"
    if not _which("xdg-open"):
        return "Não achei o xdg-open pra abrir a busca no Spotify."
    _run(cmd_spotify_search(query))
    _sleep(1.2)
    _spotify_search_once(query)
    info = _verify_playing(query, kind, before)
    if info is None:
        # One full retry: the first Enter may have landed before the
        # search UI was ready (or only opened the results page).
        paused = now_playing()
        if paused and paused.get("status") == "paused" \
                and _matches_query(paused, query):
            _run(["playerctl", "-p", paused["player"] or "spotify", "play"])
        else:
            _spotify_search_once(query)
        info = _verify_playing(query, kind, before)
    if info is not None:
        label = "a playlist" if kind == "playlist" else "a música"
        return (f"Coloquei {label} “{query}” pra tocar. "
                f"{format_now_playing_pt(info)}")
    now = now_playing()
    label = "a playlist" if kind == "playlist" else "a música"
    return (f"Busquei {label} “{query}” no Spotify, mas não consegui "
            f"confirmar que começou a tocar. {format_now_playing_pt(now)} "
            "Confere se o Spotify tá aberto e logado.")


# --- pt-BR media intents: single table for brain _INSTANT + Pilot ---------

_MEDIA_FILLER = re.compile(
    r"^\W*((ei|hey|ok|okay)\s+)?(ultron\W+)?(por favor\W+)?"
    r"|\W*(por favor|pra mim|para mim|a[ií]|ultron)?\W*$", re.I)
_MUS = r"m[uú]sica"
_TA = r"(?:t[aá]|est[aá])"


def _intent(tool: str, **args: Any):
    return lambda m: (tool, args)


def _search_intent(m: re.Match) -> tuple[str, dict[str, Any]] | None:
    kind_word = _fold(m.group("kind") or "")
    query = re.sub(r"\s+no spotify$", "", m.group("q").strip(), flags=re.I)
    query = query.strip(" \"'“”")
    if kind_word in ("playlist", "play list"):
        query = re.sub(r"^(de|da|do)\s+", "", query, flags=re.I)
        kind = "playlist"
    else:
        kind = "song"
    folded = _fold(query)
    if len(query) < 2 or folded in (
            "musica", "a musica", "uma musica", "som", "o som", "um som",
            "uma playlist", "isso", "ai", "play", "pause", "pausa",
            "volume") or folded.startswith(("volume", "de musica", "de som")):
        return None
    return ("media_control",
            {"action": "play_search", "query": query, "kind": kind})


_MEDIA_INTENTS: list[tuple[re.Pattern[str], Any]] = [
    (re.compile(rf"(?:que|qual)\s+(?:{_MUS}|som|faixa)\s+{_TA}\s+tocando"
                rf"(?:\s+agora)?|o que\s+{_TA}\s+tocando(?:\s+agora)?"
                rf"|que {_MUS} [eé] essa|qual [eé] essa {_MUS}"
                r"|what'?s playing|now playing", re.I),
     _intent("media_control", action="now_playing")),
    (re.compile(rf"(?:qual|quanto)\s+(?:[eé]\s+|{_TA}\s+)?(?:o\s+)?volume"
                rf"(?:\s+(?:do pc|do computador|a[ií]|agora))?|em quanto\s+{_TA}\s+o volume"
                rf"(?:\s+(?:do pc|do computador))?|volume\s+{_TA}\s+em quanto", re.I),
     _intent("media_control", action="get_volume")),
    (re.compile(r"(?:coloca|bota|p[oõ]e|deixa|ajusta|muda|aumenta|abaixa)"
                r"\s+o volume\s+(?:em|pra|para|no|a)\s+(?P<n>\d{1,3})"
                r"\s*(?:%|por cento)?"
                r"|volume\s+(?:em|no)\s+(?P<n2>\d{1,3})\s*(?:%|por cento)?",
                re.I),
     lambda m: ("media_control", {"action": "set_volume",
                                  "level": int(m.group("n") or m.group("n2"))})),
    (re.compile(r"(?P<dir>aumenta|sobe|abaixa|diminui|baixa)\s+o volume"
                r"(?:\s+(?:um pouco|mais|a[ií]))?", re.I),
     lambda m: ("media_control", {"action": "volume_down"
                                  if _fold(m.group("dir")) in
                                  ("abaixa", "diminui", "baixa")
                                  else "volume_up"})),
    (re.compile(r"(?:coloca|bota|p[oõ]e)\s+no mudo|tira\s+o som|silencia"
                r"|mudo|tira\s+do mudo|desmuta", re.I),
     _intent("media_control", action="mute")),
    (re.compile(rf"pr[oó]xima(?:\s+(?:{_MUS}|faixa))?"
                rf"|pula(?:\s+(?:essa|a {_MUS}|a faixa))?"
                rf"|passa\s+(?:essa|a {_MUS}|a faixa)|skip", re.I),
     _intent("media_control", action="next")),
    (re.compile(rf"anterior|{_MUS} anterior|faixa anterior"
                r"|volta\s+(?:pra|para)\s+(?:a\s+)?anterior", re.I),
     _intent("media_control", action="previous")),
    (re.compile(rf"pausa|pause(?:\s+(?:a {_MUS}|o som|isso))?"
                rf"|para\s+(?:a {_MUS}|o som|isso)", re.I),
     _intent("media_control", action="pause")),
    (re.compile(rf"d[aá] play|play|continua|retoma|volta a tocar"
                rf"|toca(?:\s+(?:a {_MUS}|o som|isso|a[ií]))?", re.I),
     _intent("media_control", action="play")),
    (re.compile(r"(?:toca|coloca|bota|p[oõ]e|quero ouvir|me coloca|me bota"
                r"|muda|troca)\s+(?:(?:a|o|uma|um)\s+)?"
                rf"(?:(?P<kind>{_MUS}|som|playlist|play list|faixa)\s+)?"
                r"(?:(?:pra|para)\s+)?(?P<q>.{2,90})", re.I),
     _search_intent),
]


def media_intent(said: str) -> tuple[str, dict[str, Any]] | None:
    """Deterministic pt-BR media intent, or None (model handles the rest).
    Strict fullmatch only: 'toca uma musica pra mim no violao' style
    requests that don't fit the table fall through untouched."""
    text = _MEDIA_FILLER.sub("", (said or "").strip())
    for pat, build in _MEDIA_INTENTS:
        m = pat.fullmatch(text)
        if m:
            out = build(m)
            if out is not None:
                return out
    return None


def media_intercept(said: str) -> str | None:
    """Pilot/brain entry point: run the intent, return the pt-BR answer."""
    intent = media_intent(said)
    if intent is None:
        return None
    _name, args = intent
    return _media_control(args)


def _media_control(args: dict[str, Any]) -> str:
    # frente07: read-back verified, pt-BR answers
    action = str(args.get("action", "")).lower().replace(" ", "_") \
        .replace("-", "_")
    if action == "now_playing":
        return format_now_playing_pt(now_playing())
    if action in ("get_volume", "volume_status"):
        return format_volume_pt(get_volume())
    if action in ("play_search", "search_play", "play_song", "play_playlist"):
        query = args.get("query") or args.get("title") or args.get("name") or ""
        kind = args.get("kind") or ("playlist" if action == "play_playlist"
                                    else "song")
        return spotify_search_and_play(str(query), str(kind))
    if action in ("set_volume", "volume_up", "volume_down", "mute"):
        tool = _volume_tool()
        if not tool:
            return "Não achei ferramenta de volume (wpctl/pactl)."
        if action == "set_volume":
            level = _clamp_level(args.get("level"))
            _run(cmd_volume_set(level, tool))
            # Setting a level while muted feels broken; unmute like users
            # expect from a volume key. wpctl/pactl both accept 0/1 here.
            _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"]
                 if tool == "wpctl" else
                 ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])
        elif action == "mute":
            _run(cmd_mute_toggle(tool))
        else:
            _run(cmd_volume_step(action == "volume_up", tool))
        vol = get_volume()  # read the real state back, never just claim it
        if vol:
            if action == "mute":
                return ("Silenciei. " if vol["muted"] else "Tirei do mudo. ") \
                    + format_volume_pt(vol)
            return format_volume_pt(vol)
        return "Mexi no volume, mas não consegui confirmar o nível."
    argv = cmd_media(action)
    if argv is None:
        return f"Não conheço a ação de mídia {action}, senhor."
    if not _which("playerctl"):
        return "O playerctl não tá instalado, então não consigo controlar a música."
    r = _run(argv)
    if r.returncode != 0:
        return "Não tem nenhum player tocando agora."
    _sleep(0.4)  # let MPRIS publish the new track/status before reading
    info = now_playing()
    if action == "pause":
        return "Pausei. " + format_now_playing_pt(info) \
            if info and info.get("title") else "Pausei."
    if action in ("play", "play_pause", "next", "previous"):
        if info and info.get("title"):
            return format_now_playing_pt(info)
        return "Dei play." if action in ("play", "play_pause") else "Pronto."
    return "Parei a música." if action == "stop" else "Pronto."


def _system_status() -> dict[str, Any]:
    """psutil if present (upstream dependency), else /proc fallbacks."""
    try:
        import psutil

        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        heavy: dict[str, float] = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                n = p.info["name"] or "?"
                heavy[n] = heavy.get(n, 0.0) + p.info["memory_info"].rss / 2**20
            except (psutil.Error, AttributeError):
                pass
        top = sorted(heavy.items(), key=lambda kv: -kv[1])[:6]
        return {
            "cpu_pct": psutil.cpu_percent(0.3),
            "ram_used_pct": mem.percent,
            "ram_free_gb": round(mem.available / 2**30, 1),
            "disk_free_gb": round(disk.free / 2**30, 1),
            "disk_used_pct": round(disk.used / disk.total * 100),
            "top_apps_by_memory": [{"app": n, "ram_mb": round(m)}
                                   for n, m in top],
        }
    except ImportError:
        return {"error": "psutil não instalado, senhor"}


def execute(action: str, args: dict[str, Any]) -> str:
    """Run a user-approved action prepared by run()."""
    if action == "open_url":
        url = str(args.get("url", "")).strip()
        if not url.startswith(("http://", "https://")):
            return "Recusando abrir endereço que não é http/https, senhor."
        return ("Abri o site, senhor." if _open_url(url)
                else "Não achei o xdg-open pra abrir o site, senhor.")

    if action == "close_app":
        target = str(args.get("name", "")).strip()
        if _is_protected_target(target):
            return f"{target} é protegido, senhor; não vou fechar."
        # Close exactly the windows resolved and shown at confirmation
        # time. Never pkill -f substring matching (review A4).
        ids = [str(i) for i in args.get("window_ids", []) if str(i).isdigit()]
        if ids and _which("xdotool"):
            for wid in ids:
                _run(["xdotool", "windowclose", wid])
            return f"Pedi para {target} fechar, senhor ({len(ids)} janela(s))."
        if _which("pkill"):
            # Exact process-name match only (-x), never -f cmdline substring.
            r = _run(["pkill", "-TERM", "-x", target.lower()])
            return (f"Fechei {target}, senhor." if r.returncode == 0
                    else f"{target} não está rodando, senhor.")
        return "Não encontrei como fechar aplicativos, senhor (xdotool/pkill)."

    if action == "set_startup":
        # Re-resolve by name; args["path"] is never trusted (review A5).
        name = str(args.get("name", "")).strip()
        hit = next((e for e in autostart_entries()
                    if e["name"].lower() == name.lower()), None)
        if hit is None:
            return f"Nenhum aplicativo de inicialização corresponde a {name}, senhor."
        original = Path(hit["path"])
        allowed_roots = [Path(d).expanduser().resolve()
                         for d in _AUTOSTART_DIRS]
        resolved = original.resolve()
        if (resolved.parent not in allowed_roots
                or resolved.suffix != ".desktop"
                or original.name != resolved.name):
            return f"Recusando alterar entrada de inicialização fora dos diretórios XDG, senhor: {name}."
        user_dir = Path(_AUTOSTART_DIRS[0]).expanduser()
        user_dir.mkdir(parents=True, exist_ok=True)
        dest = user_dir / original.name
        if dest.is_symlink():
            return f"Recusando escrever através do link simbólico {dest}, senhor."
        try:
            text = autostart_override_text(original, bool(args["enabled"]))
        except (OSError, ValueError) as exc:
            return f"Não consegui atualizar {name}, senhor: {exc}"
        if "Hidden=" not in text:
            return f"Não consegui atualizar {name}, senhor: a substituição não foi aplicada."
        dest.write_text(text, encoding="utf-8")
        return (f"{hit['name']} "
                f"{'agora vai iniciar' if args['enabled'] else 'não vai mais iniciar'} "
                "ao entrar, senhor.")

    return f"Não conheço a ação {action}, senhor."


def screenshot(path: str) -> str:
    """Full-screen PNG to *path*. mss (in-process, X11) preferred; KDE's
    spectacle / maim as subprocess fallbacks. Returns path or error text."""
    try:
        import mss  # type: ignore[import-not-found]

        with mss.mss() as sct:
            sct.shot(output=path)
        return path
    except Exception:
        pass
    tool = _pick("spectacle", "maim")
    if not tool:
        return "Não encontrei ferramenta de captura de tela, senhor (mss/spectacle/maim)."
    r = _run(cmd_screenshot(path, tool) or [])
    return path if r.returncode == 0 else "Não consegui capturar a tela, senhor."
