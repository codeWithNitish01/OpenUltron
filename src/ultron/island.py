"""A small island at the top of the screen showing what Ultron is doing, and an
"Ultron" tag beside the mouse pointer while it is using the PC.

Experimental and off by default. Windows only. Both windows are click-through,
never take focus and are left out of screen captures.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes as w
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ACCENT = (255, 59, 46)  # Ultron red
BODY = (16, 8, 8)  # warm black
BODY_HEX = "#100808"
HEIGHT = 40  # island height, in pixels at 100% scale: idle it is a circle this big
INPUT = (560, 54)  # the island while you type


STATES = {
    "hearing": "Listening",
    "follow": "Listening to you",
    "thinking": "Thinking",
    "speaking": "Speaking",
    "paused": "Microphone off",
    "error": "Microphone problem",
    "starting": "Starting",
}
_BUSY = {"hearing", "follow", "thinking", "speaking"}
WAVE = ("hearing", "follow", "speaking")  # the island shows an equalizer, no text
WAVE_WIDTH = 190


def short(text: str, limit: int = 44) -> str:
    """One line of an answer for the island."""
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def view(
    state: str, doing: dict[str, str] | None, reply: str = ""
) -> tuple[str, str, bool]:
    """(text, hint at the right, wide) for the island. No text: only the logo shows."""
    if doing:
        tool, app = doing.get("tool", ""), doing.get("app", "")
        if tool.startswith("open_"):
            text = "Opening"
        else:
            verb = "typing" if tool.endswith(("type", "keys", "key")) else "clicking"
            text = f"{app}: {verb}" if app else verb.capitalize()
        return text, "Esc to stop", True
    if state in WAVE:  # talking: the equalizer shows it, not words
        return "", "", True
    if reply:
        return short(reply), "", True
    if state in STATES and state != "paused":
        return STATES[state], "", state in _BUSY
    return "", "", False


def _logo(
    img: Any, cx: float, cy: float, r: float, state: str, k: float, soft: bool = True
) -> None:
    """The Ultron mark: a red ring around a glowing core. Dim while the mic is off."""
    from PIL import Image, ImageDraw, ImageFilter

    red = (110, 40, 36) if state == "paused" else ACCENT
    busy = state in _BUSY or state == "starting"
    if soft:  # the glow would leave a dark fringe on a colour-keyed window
        glow = Image.new("RGBA", img.size)
        ImageDraw.Draw(glow).ellipse(
            (cx - r * 1.25, cy - r * 1.25, cx + r * 1.25, cy + r * 1.25),
            fill=(*red, 160 if busy else 90),
        )
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(r * 0.45)))
    d = ImageDraw.Draw(img)
    d.ellipse(
        (cx - r, cy - r, cx + r, cy + r),
        fill=(28, 8, 8, 255),
        outline=(*red, 255),
        width=max(int(k * 1.6), int(r * 0.14)),
    )
    c = r * 0.42
    d.ellipse((cx - c, cy - c, cx + c, cy + c), fill=(*red, 255))
    h = c * 0.5
    d.ellipse(
        (cx - c * 0.6, cy - c * 0.75, cx - c * 0.6 + h, cy - c * 0.75 + h),
        fill=(255, 196, 186, 210),
    )


@lru_cache(maxsize=128)
def render(
    text: str,
    hint: str,
    size: tuple[int, int],
    scale: float,
    state: str = "idle",
    shadow: bool = True,
    logo: bool = True,
) -> Any:
    """The island as an RGBA image: a dark pill with the logo at its left end."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    k = scale * 4
    wp, hp, m = int(size[0] * k), int(size[1] * k), int(10 * k)
    img = Image.new("RGBA", (wp + 2 * m, hp + 2 * m))
    box = (m, m, m + wp, m + hp)
    if shadow:  # a window with a see-through colour key can't carry a soft shadow
        drop = Image.new("RGBA", img.size)
        ImageDraw.Draw(drop).rounded_rectangle(
            (box[0], box[1] + int(3 * k), box[2], box[3] + int(3 * k)),
            hp // 2,
            fill=(0, 0, 0, 110),
        )
        img.alpha_composite(drop.filter(ImageFilter.GaussianBlur(5 * k)))
    body = Image.new("RGBA", img.size)
    ImageDraw.Draw(body).rounded_rectangle(
        box,
        hp // 2,
        fill=(*BODY, 248),
        outline=(*ACCENT, 70),
        width=int(k),
    )
    img.alpha_composite(body)
    cy = m + hp // 2
    if logo:  # the static mark; the moving orb replaces it once it is loaded
        _logo(img, m + hp // 2, cy, hp * 0.3, state, k, shadow)
    d = ImageDraw.Draw(img)

    def font(name: str, px: int) -> Any:
        return ImageFont.truetype(f"C:/Windows/Fonts/{name}", int(px * k))

    if text:
        d.text(
            (m + int(hp * 1.1), cy),
            text,
            font=font("seguisb.ttf", 13),
            fill=(255, 238, 235, 255),
            anchor="lm",
        )
    if hint:
        d.text(
            (box[2] - int(16 * k), cy),
            hint,
            font=font("segoeui.ttf", 12),
            fill=(255, 170, 160, 200),
            anchor="rm",
        )
    return img.resize((img.width // 4, img.height // 4), Image.LANCZOS)


_ORB_DIR = Path(__file__).with_name("widget_orb")
_LOOK = {"follow": "hearing", "starting": "idle", "paused": "idle"}
_ORB_STATES = ("idle", "hearing", "thinking", "speaking", "error", "paused", "starting")
_orbs: dict[tuple[str, int], list[Any]] = {}


def _load_orb(state: str, px: int) -> list[Any]:
    """The HUD's neural orb loop for *state*, at *px* pixels (grey and dim while the
    mic is off or Ultron is starting)."""
    from PIL import Image, ImageOps, ImageSequence

    frames = []
    with Image.open(_ORB_DIR / f"{_LOOK.get(state, state)}.webp") as im:
        for f in ImageSequence.Iterator(im):
            f = f.convert("RGBA").resize((px, px), Image.LANCZOS)
            if state in ("paused", "starting"):
                grey = ImageOps.grayscale(f).convert("RGB")
                alpha = f.getchannel("A").point(lambda a: a * 55 // 100)
                f = Image.merge("RGBA", (*grey.split(), alpha))
            frames.append(f)
    return frames


def warm_orbs(px: int) -> None:
    """Load every state's loop (a second or two) so the island never waits for one."""
    for state in _ORB_STATES:
        try:
            _orbs[(state, px)] = _load_orb(state, px)
        except Exception:
            logger.warning("Orb %s could not be loaded", state, exc_info=True)


def orb_frame(state: str, px: int, now: float | None = None) -> Any:
    """The orb picture for this moment, or None while its loop is still loading."""
    frames = _orbs.get((state, px))
    if not frames:
        return None
    slow = _LOOK.get(state, state) in ("idle", "error")
    step = 0.14 if slow else 0.07  # seconds per frame, as the loops were made
    return frames[int((now if now is not None else time.time()) / step) % len(frames)]


def with_orb(body: Any, height: int, scale: float, orb: Any) -> Any:
    """*body* (a render() without its logo) with the moving orb at the left end."""
    img = body.copy()
    m, hp = int(10 * scale), int(height * scale)
    x = m + hp // 2 - orb.width // 2
    y = m + hp // 2 - orb.height // 2
    img.alpha_composite(orb, (x, y))
    return img


_HOP = 0.05  # seconds of sound per loudness value
_spoken: tuple[float, list[float]] | None = None  # when it started, its loudness
_heard = (0.0, 0.0)  # when the microphone was last read, how loud


def speaking(samples: Any, rate: int, now: float | None = None) -> None:
    """Ultron starts playing *samples*: the bars follow them."""
    global _spoken
    import numpy as np

    x = np.asarray(samples, dtype="float32")
    x = x.mean(axis=1) if x.ndim > 1 else x
    step = max(1, int(rate * _HOP))
    levels = [
        float(np.sqrt(np.mean(x[i : i + step] ** 2))) for i in range(0, len(x), step)
    ]
    peak = max(levels, default=0) or 1.0
    _spoken = (time.time() if now is None else now, [v / peak for v in levels])


def heard(block: Any, now: float | None = None) -> None:
    """One block of 16-bit microphone sound."""
    global _heard
    import numpy as np

    rms = float(np.sqrt(np.mean(np.asarray(block, dtype="float32") ** 2))) / 32768
    # ponytail: a tenth of full scale is a raised voice on a laptop microphone
    _heard = (time.time() if now is None else now, min(1.0, rms / 0.1))


def loudness(state: str, now: float) -> float | None:
    """0..1 for the sound of this moment; None when there is nothing to measure."""
    if state == "speaking":
        if _spoken:
            i = int((now - _spoken[0]) / _HOP)
            if 0 <= i < len(_spoken[1]):
                return _spoken[1][i]
        return None
    return _heard[1] if now - _heard[0] < 0.3 else None


def with_wave(img: Any, height: int, scale: float, now: float, state: str) -> Any:
    """Equalizer bars to the right of the orb: as tall as the sound of this moment is
    loud; a gentle default when there is nothing to measure (the offline voice).
    Drawn on a copy, so the cached body is left alone."""
    import math

    from PIL import ImageDraw

    img = img.copy()
    d = ImageDraw.Draw(img)
    m, hp = int(10 * scale), int(height * scale)
    left, right = m + int(hp * 1.1), img.width - m - int(hp * 0.45)
    bar, gap = max(2, round(3 * scale)), max(2, round(3 * scale))
    count = max(1, (right - left + gap) // (bar + gap))
    level = loudness(state, now)
    if level is None:
        lively = 1.0 if state == "speaking" else 0.6
    else:
        lively = 0.1 + 0.9 * level
    mid = m + hp // 2
    for i in range(count):
        # two slow waves of different speed make a bar move like a voice, not a clock
        wave = abs(math.sin(now * 6.1 + i * 0.9) * math.sin(now * 2.7 + i * 0.35))
        h = int(hp * (0.12 + 0.62 * lively * wave))
        x = left + i * (bar + gap)
        shade = 160 + int(95 * wave)
        d.rounded_rectangle(
            (x, mid - h // 2, x + bar, mid + h // 2),
            bar // 2,
            fill=(255, shade // 3, shade // 4, 255),
        )
    return img


def text_area(size: tuple[int, int], scale: float) -> tuple[int, int, int, int]:
    """x, y, width, height of the typing area inside the input island's image."""
    m, hp = int(10 * scale), int(size[1] * scale)
    x = m + int(hp * 1.1)
    return x, m + int(hp * 0.16), int(size[0] * scale) - int(hp * 1.3), int(hp * 0.68)


class _BMI(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("width", w.LONG),
        ("height", w.LONG),
        ("planes", w.WORD),
        ("bits", w.WORD),
        ("compression", w.DWORD),
        ("image", w.DWORD),
        ("x", w.LONG),
        ("y", w.LONG),
        ("used", w.DWORD),
        ("important", w.DWORD),
    ]


class _Blend(ctypes.Structure):
    _fields_ = [("op", w.BYTE), ("flags", w.BYTE), ("alpha", w.BYTE), ("fmt", w.BYTE)]


@lru_cache(maxsize=1)
def _api() -> tuple[Any, Any]:
    u = ctypes.WinDLL("user32")
    g = ctypes.WinDLL("gdi32")
    u.CreateWindowExW.restype = w.HWND
    u.CreateWindowExW.argtypes = (
        [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD]
        + [ctypes.c_int] * 4
        + [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    )
    u.GetDC.restype, u.GetDC.argtypes = w.HDC, [w.HWND]
    u.ReleaseDC.argtypes = [w.HWND, w.HDC]
    u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    u.SetWindowDisplayAffinity.argtypes = [w.HWND, w.DWORD]
    u.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
    u.UpdateLayeredWindow.argtypes = [
        w.HWND,
        w.HDC,
        ctypes.POINTER(w.POINT),
        ctypes.POINTER(w.SIZE),
        w.HDC,
        ctypes.POINTER(w.POINT),
        w.COLORREF,
        ctypes.POINTER(_Blend),
        w.DWORD,
    ]
    g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = w.HDC, [w.HDC]
    g.CreateDIBSection.restype = w.HBITMAP
    g.CreateDIBSection.argtypes = [
        w.HDC,
        ctypes.c_void_p,
        w.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        w.HANDLE,
        w.DWORD,
    ]
    g.SelectObject.restype, g.SelectObject.argtypes = w.HANDLE, [w.HDC, w.HANDLE]
    g.DeleteObject.argtypes = [w.HANDLE]
    g.DeleteDC.argtypes = [w.HDC]
    return u, g


class _Window:
    """One per-pixel-transparent window that only shows a picture."""

    def __init__(self, hidden_from_capture: bool = True):
        u, _ = _api()
        # layered, click-through, topmost, not in Alt+Tab, never activated
        ex = 0x80000 | 0x20 | 0x8 | 0x80 | 0x08000000
        self.hwnd = u.CreateWindowExW(
            ex, "STATIC", "Ultron", 0x80000000, 0, 0, 1, 1, None, None, None, None
        )
        if hidden_from_capture:
            u.SetWindowDisplayAffinity(self.hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE
        self.img: Any = None
        self.shown = False

    def show(self, img: Any, x: int, y: int) -> None:
        u, g = _api()
        if img is not self.img:
            self.img = img
            screen = u.GetDC(None)
            dc = g.CreateCompatibleDC(screen)
            bmi = _BMI(ctypes.sizeof(_BMI), img.width, -img.height, 1, 32)
            bits = ctypes.c_void_p()
            bmp = g.CreateDIBSection(
                screen, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0
            )
            old = g.SelectObject(dc, bmp)
            data = img.convert("RGBa").tobytes("raw", "BGRa")  # premultiplied
            ctypes.memmove(bits, data, len(data))
            u.UpdateLayeredWindow(
                self.hwnd,
                screen,
                ctypes.byref(w.POINT(x, y)),
                ctypes.byref(w.SIZE(img.width, img.height)),
                dc,
                ctypes.byref(w.POINT(0, 0)),
                0,
                ctypes.byref(_Blend(0, 0, 255, 1)),
                2,
            )
            g.SelectObject(dc, old)
            g.DeleteObject(bmp)
            g.DeleteDC(dc)
            u.ReleaseDC(None, screen)
        # move, stay on top, don't activate
        u.SetWindowPos(self.hwnd, w.HWND(-1), x, y, 0, 0, 0x0001 | 0x0010)
        if not self.shown:
            u.ShowWindow(self.hwnd, 4)
            self.shown = True

    def hide(self) -> None:
        if self.shown:
            _api()[0].ShowWindow(self.hwnd, 0)
            self.shown = False


def _fullscreen() -> bool:
    state = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    return state.value in (2, 3, 4)  # fullscreen app, game or presentation


class Overlay:
    """Draws both; call tick() from a thread that pumps window messages."""

    def __init__(self, hidden_from_capture: bool = True):
        self.island = _Window(hidden_from_capture)
        self.tag = _Window(hidden_from_capture)
        self.scale = ctypes.windll.user32.GetDpiForSystem() / 96
        self.width = float(HEIGHT)  # the island grows out of its circle and back
        self.animating = False
        self.waving = False  # an equalizer is on screen: redraw often
        self.px = round(HEIGHT * self.scale * 1.3)  # the orb's size, always the same
        threading.Thread(
            target=warm_orbs, args=(self.px,), daemon=True, name="island-orbs"
        ).start()

    def _eased(self, target: int) -> tuple[int, bool]:
        """One step of the island's width toward *target*; (width, arrived)."""
        step = max(6.0, abs(target - self.width) * 0.4)
        if abs(target - self.width) <= step:
            self.width = float(target)
        else:
            self.width += step if target > self.width else -step
        self.animating = self.width != target
        return round(self.width), not self.animating

    def tick(
        self,
        state: str,
        doing: dict[str, str] | None,
        island: bool,
        tag: bool,
        reply: str = "",
        typing: bool = False,
    ) -> None:
        u = ctypes.windll.user32
        s = self.scale
        if island and not typing and not _fullscreen():
            text, hint, wide = view(state, doing, reply)
            wave = not doing and state in WAVE
            target = (
                WAVE_WIDTH
                if wave
                else HEIGHT
                if not text
                else (420 if wide or hint else 230)
            )
            width, arrived = self._eased(target)
            # words appear once the island is wide enough for them
            args = (
                text if arrived else "",
                hint if arrived else "",
                (width, HEIGHT),
                s,
                state,
            )
            orb = orb_frame(state, self.px)
            if orb is None:  # still loading: the static mark stands in
                img = render(*args)
            else:
                img = with_orb(render(*args, True, False), HEIGHT, s, orb)
            self.waving = wave and arrived
            if self.waving:
                img = with_wave(img, HEIGHT, s, time.time(), state)
            self.island.show(img, (u.GetSystemMetrics(0) - img.width) // 2, 0)
        else:
            self.width, self.animating, self.waving = float(HEIGHT), False, False
            self.island.hide()
        if tag and doing:
            img = render("Ultron", "", (86, 26), s)
            p = w.POINT()
            u.GetCursorPos(ctypes.byref(p))
            x, y = p.x + int(8 * s), p.y + int(12 * s)
            right = u.GetSystemMetrics(76) + u.GetSystemMetrics(78)
            if x + img.width > right:  # keep it on screen at the right edge
                x = p.x - img.width
            self.tag.show(img, x, y)
        else:
            self.tag.hide()
