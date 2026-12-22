"""Pilot mode Linux glue (Debian + KDE + X11) -- prototype.

Upstream ``pilot_mode.py`` is already platform-neutral except for two
Windows bits: ``_Stop`` (Esc-twice via GetAsyncKeyState + mouse-move via
GetCursorPos) and ``_cursor_pos``. Everything else -- prompt, command
parser, streaming, rounds, confirm gates via the brain's ``_run_tool`` --
works unchanged once ``desktop_elements`` exists on Linux
(see linux_desktop_control.py).

This module provides drop-in replacements:

* ``cursor_pos()``  -- xdotool getmouselocation
* ``StopWatcher``   -- mouse-moved stop (xdotool polling) + Esc-twice stop
  via python-xlib RECORD extension when available; degrades to
  mouse-move-only with a clear ``esc_available`` flag.
* Coordinate MVP helpers for ``desktop_point``-style clicking by sight:
  ``screenshot_png()`` + ``click_fraction()`` (model answers in 0-1000
  relative coords, we map to pixels) so a vision model can drive apps
  whose AT-SPI tree is empty (games, some Electron apps).

No real desktop is touched unless these are called on one; command
construction and coordinate math are pure and unit-tested headless.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from typing import Any

MOVED_PX = 120  # same threshold as upstream pilot_mode


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------


def parse_cursor_pos(shell_output: str) -> tuple[int, int] | None:
    m = dict(re.findall(r"^([XY])=(\d+)$", shell_output, re.M))
    if "X" in m and "Y" in m:
        return int(m["X"]), int(m["Y"])
    return None


def fraction_to_pixel(fx: float, fy: float,
                      width: int, height: int) -> tuple[int, int]:
    """Model-friendly 0..1000 relative coords -> clamped screen pixels."""
    fx = max(0.0, min(float(fx), 1000.0))
    fy = max(0.0, min(float(fy), 1000.0))
    return (min(width - 1, int(fx / 1000 * width)),
            min(height - 1, int(fy / 1000 * height)))


def moved_far(a: tuple[int, int] | None, b: tuple[int, int] | None,
              threshold: int = MOVED_PX) -> bool:
    if a is None or b is None:
        return False
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) > threshold


def cmd_cursor_pos() -> list[str]:
    return ["xdotool", "getmouselocation", "--shell"]


def cmd_screen_size() -> list[str]:
    return ["xdotool", "getdisplaygeometry"]


def parse_screen_size(output: str) -> tuple[int, int] | None:
    m = re.search(r"(\d+)\s+(\d+)", output or "")
    return (int(m[1]), int(m[2])) if m else None


# --------------------------------------------------------------------------
# Runtime (only touches the desktop when called on one)
# --------------------------------------------------------------------------

_runner = None
_which = shutil.which


def _run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess:
    if _runner is not None:
        return _runner(argv, **kw)
    return subprocess.run(argv, capture_output=True, text=True,
                          timeout=kw.pop("timeout", 5), **kw)


def cursor_pos() -> tuple[int, int] | None:
    if not _which("xdotool"):
        return None
    return parse_cursor_pos(_run(cmd_cursor_pos()).stdout or "")


def screen_size() -> tuple[int, int] | None:
    if not _which("xdotool"):
        return None
    return parse_screen_size(_run(cmd_screen_size()).stdout or "")


def screenshot_png(path: str) -> str:
    """Delegate to linux_pc_control.screenshot (mss/spectacle/maim)."""
    try:  # integrated tree: ultron.server.pilot_linux
        from .linux_pc_control import screenshot
    except ImportError:  # standalone prototype files side by side
        from linux_pc_control import screenshot

    return screenshot(path)


def click_fraction(fx: float, fy: float, *, double: bool = False,
                   right: bool = False) -> str:
    """Click at relative 0..1000 coords (vision-model MVP path)."""
    size = screen_size()
    if size is None:
        return "Não consigo saber o tamanho da tela, senhor (xdotool faltando?)."
    x, y = fraction_to_pixel(fx, fy, *size)
    try:
        from .linux_desktop_control import click_at
    except ImportError:
        from linux_desktop_control import click_at

    click_at(x, y, double=double, right=right)
    return f"Cliquei em {x},{y}, senhor."


class StopWatcher:
    """Upstream _Stop analogue: Esc twice within a second, or the user
    moving the mouse, stops a Pilot run.

    Mouse: poll xdotool at 150 ms (was 25 ms = ~40 subprocesses/s).
    Esc: python-xlib RECORD extension if importable; otherwise
    ``esc_available`` is False and only mouse-move stops the run -- the
    caller should tell the user which stop switches are live.
    ``close()`` stops both threads: the RECORD context is disabled via a
    second display connection (the only clean cross-thread stop), then
    threads are joined. If the cursor cannot be read at ``mark()`` the
    watcher fails closed (stops the run) instead of silently losing the
    mouse kill-switch.
    """

    def __init__(self, poll_s: float = 0.15) -> None:
        self.why = ""
        self.quiet_until = 0.0  # our own Esc presses don't count
        self._grace_until = 0.0  # mark() grace: our own click settles
        self.cursor: tuple[int, int] | None = None
        self.esc_available = False
        self.mouse_available = False
        self._poll_s = max(poll_s, 0.05)
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._esc_presses: list[float] = []
        self._record_display: Any = None
        self._record_ctx: Any = None
        self._threads = [
            threading.Thread(target=self._watch_mouse, daemon=True,
                             name="pilot-mouse"),
            threading.Thread(target=self._watch_esc, daemon=True,
                             name="pilot-esc"),
        ]
        for t in self._threads:
            t.start()

    # -- interface used by pilot_mode -------------------------------------
    def mark(self) -> None:
        self._grace_until = time.time() + 2.0
        self.cursor = cursor_pos()
        self.mouse_available = self.cursor is not None
        if not self.mouse_available and not self.why:
            # Fail closed: without a cursor baseline the mouse stop
            # switch cannot work, so do not drive blind.
            self.why = ("Não consigo ler a posição do mouse, senhor, então a trava "
                        "de parada pelo mouse não funcionaria. Parando.")

    def moved(self) -> bool:
        if time.time() < getattr(self, "_grace_until", 0):
            self.cursor = cursor_pos() or self.cursor
            return bool(self.why)
        with self._lock:
            if self.cursor and not self.why:
                if moved_far(self.cursor, cursor_pos()):
                    self.why = "Você mexeu o mouse, então eu parei, senhor."
            return bool(self.why)

    def close(self) -> None:
        self._done.set()
        # Disable RECORD from a second connection so _watch_esc returns
        # instead of leaking a thread + X connection per Pilot run.
        if self._record_display is not None and self._record_ctx is not None:
            try:
                from Xlib import display  # type: ignore[import-not-found]

                ctrl = display.Display()
                try:
                    ctrl.record_disable_context(self._record_ctx)
                    ctrl.sync()
                finally:
                    ctrl.close()
            except Exception:
                pass
        for t in self._threads:
            t.join(timeout=2.0)
        if self._record_display is not None:
            try:
                self._record_display.close()
            except Exception:
                pass
            self._record_display = None
            self._record_ctx = None

    # -- internals ---------------------------------------------------------
    def note_esc(self, now: float | None = None) -> None:
        """Record one Esc press; two within 1 s (outside quiet window)
        stop the run. Pure logic, unit-tested."""
        now = time.time() if now is None else now
        with self._lock:
            if now < self.quiet_until:
                return
            self._esc_presses = [t for t in self._esc_presses
                                 if now - t < 1.0] + [now]
            if len(self._esc_presses) >= 2:
                self.why = "Você apertou Esc duas vezes, então eu parei, senhor."

    def _watch_mouse(self) -> None:
        while not self._done.is_set():
            if self.cursor is not None:  # only poll once marked
                self.moved()
            self._done.wait(self._poll_s)

    def _watch_esc(self) -> None:
        try:
            from Xlib import X, display  # type: ignore[import-not-found]
            from Xlib.ext import record  # type: ignore[import-not-found]
        except Exception:
            return  # esc_available stays False; mouse stop still works
        try:
            d = display.Display()
            if not d.has_extension("RECORD"):
                d.close()
                return
            ctx = d.record_create_context(
                0,
                [record.AllClients],
                [{"core_requests": (0, 0), "core_replies": (0, 0),
                  "ext_requests": (0, 0, 0, 0),
                  "ext_replies": (0, 0, 0, 0),
                  "delivered_events": (0, 0),
                  "device_events": (X.KeyPress, X.KeyPress),
                  "errors": (0, 0),
                  "client_started": False, "client_died": False}])
            self._record_display = d
            self._record_ctx = ctx
            self.esc_available = True
            esc_keycode = d.keysym_to_keycode(0xFF1B)  # Escape

            def handler(reply: Any) -> None:
                if reply.category != record.FromServer or reply.client_swapped:
                    return
                data = reply.data
                while len(data) >= 32:
                    event, data = data[:32], data[32:]
                    if event[0] & 0x7F == X.KeyPress \
                            and event[1] == esc_keycode:
                        self.note_esc()

            d.record_enable_context(ctx, handler)  # until close() disables
        except Exception:
            self.esc_available = False
