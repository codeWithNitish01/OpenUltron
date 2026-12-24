"""What the Advanced panel in the HUD shows: every place Ultron keeps its state.

The Advanced section answers "where does this live?" for anything that is normally
buried in the Settings drawer or on disk:

- settings: the HUD's own look/voice settings (the browser's localStorage) and the
  server-side brain settings file.
- tools: every tool Ultron can use, with its group and whether it is switched on.
- files: known runtime files and databases under Ultron's home directory
  (``~/.openjarvis`` by default, or ``$OPENJARVIS_HOME``), with size, modified time and
  a short description.

File contents are never returned, by anything in this module or by any route: a name,
a size and a date answer "where does this live?", and a list of words to hide
always misses something (``cloud-keys.env`` holds a calendar link that is itself a
secret, ``inference.json`` holds keys inside URLs, ``ultron.db`` holds the user's
memories). Ultron reads its own files; nobody reads them back out over HTTP.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

# Files the Advanced panel knows about: (relative name, title, description).
KNOWN_FILES: tuple[tuple[str, str, str], ...] = (
    (
        "cloud-keys.env",
        "cloud-keys.env",
        "Saved AI provider, API base, API keys, local model and OLLAMA_HOST. "
        "Written by Start Ultron.cmd --setup and the Model & provider panel.",
    ),
    (
        "config.toml",
        "config.toml",
        "Ultron's main configuration (engines, default model, tools, MCP servers).",
    ),
    (
        "inference.json",
        "inference.json",
        "The chosen inference source (local llama.cpp / Ollama / custom) and host.",
    ),
    (
        "desktop.json",
        "desktop.json",
        "The desktop app's settings: listening, wake word, tray icon, widget position.",
    ),
    (
        "frontend.json",
        "frontend.json",
        "The running HUD (Vite) process: port, pids, launch token.",
    ),
    (
        "server.json",
        "server.json",
        "The running API server: host, port, pid.",
    ),
    (
        "accessibility.json",
        "accessibility.json",
        "Accessibility settings (ADHD mode and similar).",
    ),
    (
        "tools_off.json",
        "tools_off.json",
        "The list of tools the user switched off in the Tools menu.",
    ),
    (
        "desktop.log",
        "desktop.log",
        "Desktop app log: voice, wake word, tray, errors (newest at the end).",
    ),
    (
        "desktop-services.log",
        "desktop-services.log",
        "Background services log: API server and HUD startup output.",
    ),
    (
        "ultron.db",
        "ultron.db",
        "SQLite database: action log, memory, reminders, key/value state.",
    ),
    (
        "memory.db",
        "memory.db",
        "SQLite database: the memory backend (when the native backend is installed).",
    ),
    (
        "knowledge.db",
        "knowledge.db",
        "SQLite database: knowledge and document search.",
    ),
)


def config_dir() -> Path:
    return get_config_dir()


def _describe(path: Path) -> dict[str, Any]:
    try:
        st = path.stat()
        size = st.st_size
        modified = st.st_mtime
        is_dir = path.is_dir()
    except OSError:
        return {"exists": False, "size": 0, "modified": None, "is_dir": False}
    return {
        "exists": True,
        "size": size,
        "modified": modified,
        "modified_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(modified)),
        "is_dir": is_dir,
    }


def list_files(extra: list[Path] | None = None) -> list[dict[str, Any]]:
    """Every known runtime file with metadata. Never includes contents."""
    root = config_dir()
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name, title, description in KNOWN_FILES:
        seen.add(name)
        path = root / name
        meta = _describe(path)
        items.append(
            {
                "name": name,
                "path": str(path),
                "title": title,
                "description": description,
                "kind": "log" if name.endswith(".log") else "file",
                **meta,
            }
        )
    for path in extra or []:
        if path.name in seen:
            continue
        seen.add(path.name)
        items.append(
            {
                "name": path.name,
                "path": str(path),
                "title": path.name,
                "description": "",
                "kind": "file",
                **_describe(path),
            }
        )
    return items


__all__ = [
    "KNOWN_FILES",
    "config_dir",
    "list_files",
]
