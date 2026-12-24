"""Everything the Start menu can open, so "open X" isn't limited to a fixed list.

The idea of taking the list from Get-StartApps follows OpenSky (MIT).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time

logger = logging.getLogger(__name__)

_TTL = 600
_cache: tuple[float, dict[str, str]] = (0.0, {})

# Turkish and everyday names for what Windows lists in English.
NAMES = {
    "not defteri": "notepad",
    "hesap makinesi": "calculator",
    "dosya gezgini": "file explorer",
    "ayarlar": "settings",
    "görev yöneticisi": "task manager",
    "denetim masası": "control panel",
    "komut istemi": "command prompt",
    "mağaza": "microsoft store",
    "ekran alıntısı aracı": "snipping tool",
    "windows güvenliği": "windows security",
    "fotoğraflar": "photos",
    "saat": "clock",
    "kamera": "camera",
}
FOLDERS = {
    name: target
    for target, names in {
        "shell:Downloads": ("downloads", "indirilenler"),
        "shell:Personal": ("documents", "belgeler", "belgelerim"),
        "shell:Desktop": ("desktop", "masaüstü"),
        "shell:My Pictures": ("pictures", "resimler"),
        "shell:My Video": ("videos", "videolar"),
    }.items()
    for name in names
}


def spoken(name: str) -> str:
    """What was said, as a lookup key: "İndirilenler klasörü" -> "indirilenler"."""
    key = name.replace("İ", "i").casefold().strip(" .!?")
    key = re.sub(
        r"^(the|my)\s+|\s+(folder|klasörü|klasör|browser|app|application|program|"
        r"uygulaması|uygulamasını)$",
        "",
        key,
    ).strip()
    return NAMES.get(key, key)


def fixed_target(key: str) -> str | None:
    """A known folder or a Settings page. No other address is ever opened from here."""
    if re.fullmatch(r"ms-settings:[a-z0-9-]*", key):
        return key
    return FOLDERS.get(key)


def match(key: str, names: list[str]) -> str | None:
    """Exact, then starts with, then whole word; never a few letters inside a word."""
    if key in names:
        return key
    if len(key) < 3:
        return None
    for found in (
        [n for n in names if n.startswith(key + " ")],
        [n for n in names if re.search(rf"(?<!\w){re.escape(key)}(?!\w)", n)],
    ):
        if found:
            return min(found, key=len)
    return None


def start_apps() -> dict[str, str]:
    """{name: AppID} from Get-StartApps, Store apps included."""
    global _cache
    if _cache[1] and time.time() - _cache[0] < _TTL:
        return _cache[1]
    try:
        out = subprocess.run(  # noqa: S603 -- a fixed command
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                "Get-StartApps | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            encoding="utf-8-sig",
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        apps = {
            a["Name"].casefold(): a["AppID"]
            for a in json.loads(out)
            if not a["AppID"].lower().endswith((".txt", ".html", ".url", ".pdf"))
        }
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        logger.warning("Could not list the Start menu apps", exc_info=True)
        return {}
    _cache = (time.time(), apps)
    return apps


def open_start_app(app_id: str) -> None:
    os.startfile("shell:AppsFolder\\" + app_id)  # noqa: S606 -- from Get-StartApps
