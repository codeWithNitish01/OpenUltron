"""Capture a target window and run approved actions against it.

Windows-only glue that reuses Ultron's existing desktop-control primitives:
UI Automation for the window's visible text, the same screenshot helper used
by the desktop tools, and the real keyboard/mouse helpers. Everything is
imported lazily and failures come back as data (``SessionSnapshot.error``),
so the copilot loop keeps running on a host without these pieces.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from ultron.session_copilot.approval import ActionProposal
from ultron.session_copilot.window_target import WindowInfo

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"
_MAX_TEXT = 20_000


@dataclass(slots=True)
class SessionSnapshot:
    """What the copilot saw in the target window at one moment.

    ``text`` is the readable text of the window's controls; ``image_path`` is
    set only when a screenshot was requested and saved. ``error`` is non-empty
    when capture was partial or failed -- the loop still gets a snapshot.
    """

    window: Optional[WindowInfo] = None
    text: str = ""
    image_path: str = ""
    captured_at: str = ""
    error: str = ""

    def as_prompt_block(self) -> str:
        """Compact text form handed to the model."""
        head = (
            f"Window: {self.window.title} ({self.window.process})"
            if self.window
            else "Window: ?"
        )
        body = self.text or "(no readable text)"
        return f"{head}\nCaptured: {self.captured_at}\n--- session text ---\n{body}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_window_text(win: Any) -> str:
    from ultron.server.desktop_control import _snapshot

    lines: list[str] = []
    for element in _snapshot(win, fresh=True):
        name = (element.name or "").strip()
        if name:
            lines.append(name)
    return "\n".join(lines)[:_MAX_TEXT]


def _save_window_picture(win: Any, directory: Path) -> str:
    from ultron.server.desktop_control import _picture

    shot = _picture(win)
    if shot is None:
        return ""
    img, _box = shot
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"session-{datetime.now().strftime('%Y%m%d-%H%M%S')}.png"
    img.save(path)
    return str(path)


def capture_window(
    window: WindowInfo,
    *,
    screenshot_dir: Optional[Path] = None,
) -> SessionSnapshot:
    """Read the target window's text and optionally save a screenshot.

    Never raises. On a non-Windows host, or when UI Automation is missing or
    the window already closed, the snapshot carries an ``error`` instead.
    """
    snap = SessionSnapshot(window=window, captured_at=_now_iso())
    if not _IS_WINDOWS:
        snap.error = "window capture requires Windows"
        return snap
    try:
        import uiautomation as auto
    except Exception as exc:  # optional dependency
        snap.error = f"UI Automation unavailable: {type(exc).__name__}: {exc}"
        return snap
    try:
        win = auto.ControlFromHandle(window.handle)
        if win is None:
            snap.error = "target window is gone"
            return snap
        snap.text = _read_window_text(win)
        if screenshot_dir is not None:
            snap.image_path = _save_window_picture(win, Path(screenshot_dir))
    except Exception as exc:
        snap.error = f"capture failed: {type(exc).__name__}: {exc}"
    return snap


def execute_action(proposal: ActionProposal, window: WindowInfo) -> str:
    """Run one already-approved action in *window*; return a short result note.

    The caller is responsible for approval -- this function does not ask.
    MCP actions are not handled here (the bridge owns them); they raise
    ``ValueError`` so a wiring mistake is loud instead of silent.
    """
    if not _IS_WINDOWS:
        raise RuntimeError("session actions require Windows")
    from ultron.server.desktop_control import click_at, focus, press, type_text

    if not focus(window.handle):
        raise RuntimeError("could not bring the target window to the front")

    if proposal.kind == "type":
        type_text(proposal.text)
        return f"typed {len(proposal.text)} characters"
    if proposal.kind == "keys":
        press(proposal.text)
        return f"sent keys {proposal.text!r}"
    if proposal.kind == "click":
        click_at(int(proposal.payload["x"]), int(proposal.payload["y"]))
        return f"clicked ({proposal.payload['x']}, {proposal.payload['y']})"
    if proposal.kind == "mcp":
        raise ValueError("MCP actions are executed by the MCP bridge, not the window")
    raise ValueError(f"unknown action kind {proposal.kind!r}")


__all__ = ["SessionSnapshot", "capture_window", "execute_action"]
