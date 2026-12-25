"""Target the window a session copilot watches.

A target is a visible top-level window identified by a title and/or process
substring, e.g. ``title="RustDesk"`` or ``process="TeamViewer"``. Matching is
case-insensitive and deliberately plain so a user can point the copilot at a
remote-desktop window showing a shell session without knowing its handle.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import sys
from dataclasses import dataclass

_IS_WINDOWS = sys.platform == "win32"


@dataclass(frozen=True, slots=True)
class WindowInfo:
    """One visible top-level window.

    Attributes
    ----------
    handle:
        Native window handle (HWND) as an integer.
    title:
        Window title as shown in the taskbar.
    process:
        Executable name of the owning process (``notepad.exe``), or ``""``
        when the process could not be inspected.
    """

    handle: int
    title: str
    process: str

    @property
    def process_name(self) -> str:
        """Process name without the ``.exe`` suffix, lower-cased."""
        return self.process.lower().removesuffix(".exe")


def _process_name(pid: int) -> str:
    try:
        import psutil

        return psutil.Process(pid).name()
    except Exception:  # process may have exited, or psutil is unavailable
        return ""


def enumerate_windows() -> list[WindowInfo]:
    """Visible top-level windows with a title, front-most first.

    Returns an empty list on non-Windows hosts. Uses ``EnumWindows`` directly
    (milliseconds) rather than UI Automation, which takes seconds per call.
    """
    if not _IS_WINDOWS:
        return []

    user32 = ctypes.windll.user32
    found: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        pid = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found.append(WindowInfo(int(hwnd), buf.value, _process_name(pid.value)))
        return True

    user32.EnumWindows(each, 0)
    return found


def filter_windows(
    windows: list[WindowInfo],
    title: str = "",
    process: str = "",
) -> list[WindowInfo]:
    """Windows matching every non-empty filter, preserving input order.

    ``title`` and ``process`` are case-insensitive substrings. An empty filter
    matches everything, so ``filter_windows(windows)`` is a copy of the list.
    """
    title_want = title.strip().lower()
    process_want = process.strip().lower().removesuffix(".exe")
    out: list[WindowInfo] = []
    for window in windows:
        if title_want and title_want not in window.title.lower():
            continue
        if process_want and process_want not in window.process_name:
            continue
        out.append(window)
    return out


def select_target(
    windows: list[WindowInfo],
    title: str = "",
    process: str = "",
) -> WindowInfo | None:
    """The front-most window matching the filters, or ``None``.

    Refuses to guess when both filters are empty: an unfiltered pick could
    latch onto the copilot's own terminal or an unrelated window.
    """
    if not title.strip() and not process.strip():
        return None
    matches = filter_windows(windows, title=title, process=process)
    return matches[0] if matches else None


__all__ = ["WindowInfo", "enumerate_windows", "filter_windows", "select_target"]
