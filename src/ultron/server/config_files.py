"""What the Advanced settings panel in the HUD shows: every place Ultron keeps its state.

The Advanced section answers "where does this live?" for anything that is normally
buried in the Settings drawer or on disk:

- settings: the HUD's own local look/voice settings (stored in the browser's localStorage)
  and the server-side brain settings file.
- tools: every tool Ultron can use, with its group and whether it is switched on
  (the same data as ``GET /v1/ultron/tools``).
- files: known runtime files and databases under Ultron's home directory
  (``~/.openjarvis`` by default, or ``$OPENJARVIS_HOME``), with size, modified time and
  a short description. File contents are never returned here, and paths are restricted
  to the Ultron home directory (no arbitrary reads).
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

_SECRET_WORDS = ("KEY", "SECRET", "TOKEN", "PASSWORD", "PASS", "COOKIE")
_REDACTED = "•••••••• (hidden)"


def _redact(text: str) -> str:
    """Hide secrets in a value before it leaves the server.

    Never returns any of: API keys in Ultron's env, key=value lines whose key name
    looks secret, or bearer tokens. Uses the brain's own redactor when available.
    """
    try:
        from ultron.server.ultron_safety import redact

        text = redact(text)
    except Exception:
        pass
    for k, v in os.environ.items():
        if any(w in k.upper() for w in _SECRET_WORDS) and len(v) >= 8:
            text = text.replace(v, _REDACTED)
    out = []
    for line in text.splitlines():
        if "=" in line:
            key = line.split("=", 1)[0].strip()
            if any(w in key.upper() for w in _SECRET_WORDS):
                out.append(f"{key}={_REDACTED}")
                continue
        if "Bearer " in line:
            line = line.split("Bearer ", 1)[0] + "Bearer " + _REDACTED
        out.append(line)
    return "\n".join(out)


# Files the Advanced panel knows about: (relative name, title, description).
# Only these paths can be read; anything else is refused with 404.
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


def _resolved_known(name: str) -> Path | None:
    """Return the known file's path, or None if `name` isn't in KNOWN_FILES.

    Only known file names can be read: no user-supplied paths ever touch the disk.
    """
    for known, _title, _desc in KNOWN_FILES:
        if known == name:
            return (config_dir() / known).resolve()
    return None


def read_file(name: str, *, max_bytes: int = 200_000) -> dict[str, Any]:
    """Read a known runtime file with secrets redacted and size capped."""
    path = _resolved_known(name)
    if path is None:
        raise KeyError(name)
    meta = _describe(path)
    if not meta["exists"]:
        return {
            "name": name,
            "path": str(path),
            "exists": False,
            "text": "",
            "truncated": False,
            "redacted": False,
            "size": 0,
        }
    raw = path.read_bytes()
    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[-max_bytes:]  # logs: the newest lines are at the end
    text = raw.decode("utf-8", errors="replace")
    redacted_text = _redact(text)
    return {
        "name": name,
        "path": str(path),
        "exists": True,
        "text": redacted_text,
        "truncated": truncated,
        "redacted": redacted_text != text,
        "size": meta["size"],
    }


__all__ = [
    "KNOWN_FILES",
    "config_dir",
    "list_files",
    "read_file",
]
