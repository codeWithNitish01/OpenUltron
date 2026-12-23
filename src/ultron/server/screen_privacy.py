"""Black out what must not be in a screenshot: password boxes and listed apps.

A screenshot can go to a cloud vision model. Windows that match
``ULTRON_SCREEN_HIDE`` (comma separated, matched in the program name and the
title) and every password box Windows reports are painted over first. A web page
or app that does not report its password box is not covered by the second rule.
A window that does not answer in time is painted over as a whole: it might be
showing one.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import os
import sys
import threading
import time
from typing import Any

import psutil

Rect = tuple[int, int, int, int]
_DEFAULT_HIDE = "keepass,bitwarden,1password,.env"
_SEARCH_LIMIT = 1.0  # seconds for all windows together; they are asked in parallel
# searches still running from an earlier screenshot: don't pile more on a stuck app
_stuck: dict[int, threading.Thread] = {}


def hidden_names() -> list[str]:
    raw = os.environ.get("ULTRON_SCREEN_HIDE", _DEFAULT_HIDE)
    return [n.strip().lower() for n in raw.split(",") if n.strip()]


def _windows() -> list[tuple[int, str, str, Rect]]:
    """Visible top-level windows: (hwnd, program, title, rect)."""
    user32 = ctypes.windll.user32
    found: list[tuple[int, str, str, Rect]] = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _lp: int) -> bool:
        cloaked = ctypes.c_int(0)  # "visible" but not drawn: a suspended Store app
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            w.HWND(hwnd), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        shown = user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd)
        if shown and not cloaked.value:
            title = ctypes.create_unicode_buffer(300)
            user32.GetWindowTextW(hwnd, title, 300)
            if title.value:
                pid, r = w.DWORD(), w.RECT()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                try:
                    program = psutil.Process(pid.value).name()
                except psutil.Error:
                    program = ""
                rect = (r.left, r.top, r.right, r.bottom)
                found.append((hwnd, program, title.value, rect))
        return True

    user32.EnumWindows(each, 0)
    return found


def _password_boxes(hwnd: int) -> list[Rect]:
    """On-screen password boxes of one window, as Windows' accessibility tells it."""
    import uiautomation as auto
    from uiautomation import uiautomation as U

    with auto.UIAutomationInitializerInThread():
        iu = U._AutomationClient.instance().IUIAutomation
        is_password = iu.CreatePropertyCondition(30019, True)
        hits = iu.ElementFromHandle(hwnd).FindAll(4, is_password)  # 4: descendants
        rects = []
        for i in range(hits.Length):
            el = hits.GetElement(i)
            if not el.CurrentIsOffscreen:
                r = el.CurrentBoundingRectangle
                rects.append((r.left, r.top, r.right, r.bottom))
        return rects


def _search(windows: list[tuple[int, Rect]]) -> list[Rect]:
    """The password boxes of each window; the whole window if it can't say in time."""
    found: dict[int, list[Rect]] = {}

    def ask(hwnd: int) -> None:
        try:
            found[hwnd] = _password_boxes(hwnd)
        except Exception:  # elevated, closing: no answer, so the window is painted
            pass

    started: dict[int, threading.Thread] = {}
    for hwnd, _ in windows:
        earlier = _stuck.get(hwnd)
        if earlier is None or not earlier.is_alive():
            _stuck.pop(hwnd, None)
            started[hwnd] = threading.Thread(target=ask, args=(hwnd,), daemon=True)
            started[hwnd].start()
    deadline = time.monotonic() + _SEARCH_LIMIT
    for hwnd, thread in started.items():
        thread.join(max(deadline - time.monotonic(), 0))
        if thread.is_alive():
            _stuck[hwnd] = thread
    rects: list[Rect] = []
    for hwnd, rect in windows:
        rects += found[hwnd] if hwnd in found else [rect]
    return rects


def _private_rects(box: Rect) -> list[Rect]:
    names, rects, ask = hidden_names(), [], []
    for hwnd, program, title, rect in _windows():
        if rect[2] <= box[0] or rect[0] >= box[2]:
            continue
        if rect[3] <= box[1] or rect[1] >= box[3]:
            continue
        text = f"{program} {title}".lower()
        if any(n in text for n in names):
            # ponytail: the whole rectangle, even where another window covers it
            rects.append(rect)
            continue
        ask.append((hwnd, rect))
    return rects + _search(ask)


def cover(img: Any, left: int, top: int) -> Any:
    """Paint over the private parts of *img*, whose corner is at (left, top).

    Windows only; elsewhere the picture comes back unchanged.
    """
    if sys.platform != "win32":
        return img
    from PIL import ImageDraw

    box = (left, top, left + img.width, top + img.height)
    draw = ImageDraw.Draw(img)
    # Pillow grabs real pixels; ask Windows for rectangles in the same units,
    # or a scaled display would get the paint in the wrong place.
    aware = ctypes.windll.user32.SetThreadDpiAwarenessContext
    aware.restype, aware.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    before = aware(ctypes.c_void_p(-4))  # per monitor
    try:
        rects = _private_rects(box)
    finally:
        aware(before)
    for x1, y1, x2, y2 in rects:
        x1, y1 = max(x1 - left, 0), max(y1 - top, 0)
        x2, y2 = min(x2 - left, img.width), min(y2 - top, img.height)
        if x2 > x1 and y2 > y1:
            draw.rectangle((x1, y1, x2 - 1, y2 - 1), fill=(0, 0, 0))
    return img
