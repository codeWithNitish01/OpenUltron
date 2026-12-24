"""Black out what must not be in a screenshot: password boxes and listed apps.

A screenshot can go to a cloud vision model. Windows that match
``ULTRON_SCREEN_HIDE`` (comma separated, matched in the program name and the
title) and every password box Windows reports are painted over first. A web page
or app that does not report its password box is not covered by the second rule.
Only the part of a window that shows is painted or searched: what lies under an
opaque window in front of it is not in the picture. A window that does not answer
in time has all of that part painted over: it might be showing a password box.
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


def _frame(hwnd: int) -> Rect:
    """The window as drawn: GetWindowRect also counts the invisible resize border."""
    r = w.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(
        w.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)
    ):
        ctypes.windll.user32.GetWindowRect(w.HWND(hwnd), ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def _hides(hwnd: int) -> bool:
    """False if something behind the window may show through it.

    Not seen: translucency without these marks, such as Windows Terminal opacity.
    Its style bits match the browser's, so they cannot tell the two apart.
    """
    user32 = ctypes.windll.user32
    # layered (0x80000) or click-through (0x20): overlays such as NVIDIA's
    if user32.GetWindowLongW(w.HWND(hwnd), -20) & (0x80000 | 0x20):
        return False
    r = w.RECT()
    return not user32.GetWindowRgnBox(w.HWND(hwnd), ctypes.byref(r))  # no odd shape


def _minus(parts: list[Rect], cut: Rect) -> list[Rect]:
    """*parts* without what lies under *cut*."""
    left: list[Rect] = []
    for x1, y1, x2, y2 in parts:
        a, b = max(x1, cut[0]), max(y1, cut[1])
        c, d = min(x2, cut[2]), min(y2, cut[3])
        if a >= c or b >= d:
            left.append((x1, y1, x2, y2))
            continue
        pieces = ((x1, y1, x2, b), (x1, d, x2, y2), (x1, b, a, d), (c, b, x2, d))
        left += [p for p in pieces if p[0] < p[2] and p[1] < p[3]]
    return left


def _windows() -> list[tuple[int, str, str, Rect, Rect | None]]:
    """Visible top-level windows, front first: (hwnd, program, title, rect, solid)."""
    user32 = ctypes.windll.user32
    found: list[tuple[int, str, str, Rect, Rect | None]] = []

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
                pid = w.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                try:
                    program = psutil.Process(pid.value).name()
                except psutil.Error:
                    program = ""
                rect = _frame(hwnd)
                solid = rect if _hides(hwnd) else None
                found.append((hwnd, program, title.value, rect, solid))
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


def _search(windows: list[tuple[int, list[Rect]]]) -> list[Rect]:
    """The password boxes in each window's showing parts; all of those parts if it
    can't say in time."""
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
    for hwnd, parts in windows:
        if hwnd not in found:
            rects += parts
            continue
        for x1, y1, x2, y2 in found[hwnd]:  # a box may be partly or wholly covered
            for a, b, c, d in parts:
                cut = (max(x1, a), max(y1, b), min(x2, c), min(y2, d))
                if cut[0] < cut[2] and cut[1] < cut[3]:
                    rects.append(cut)
    return rects


def _private_rects(box: Rect) -> list[Rect]:
    names, rects, ask = hidden_names(), [], []
    covers: list[Rect] = []  # the solid windows in front of the one in hand
    for hwnd, program, title, rect, solid in _windows():
        cut = (max(rect[0], box[0]), max(rect[1], box[1]))
        cut += (min(rect[2], box[2]), min(rect[3], box[3]))
        parts = [cut] if cut[0] < cut[2] and cut[1] < cut[3] else []
        for front in covers:
            parts = _minus(parts, front)
        if solid:
            covers.append(solid)
        if not parts:  # outside the picture or fully covered: nothing to ask
            continue
        text = f"{program} {title}".lower()
        if any(n in text for n in names):
            rects += parts
        else:
            ask.append((hwnd, parts))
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
