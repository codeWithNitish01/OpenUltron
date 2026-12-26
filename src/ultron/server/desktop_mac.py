"""The macOS half of desktop_control: how to see and touch other apps on a Mac.

desktop_control keeps everything that decides (the tools, "say yes first", password
checks, Pilot's stop switch) and calls the small functions here instead of Windows'
user32 and UI Automation. Windows are read with the Accessibility API, input goes out
as Quartz events, pictures come from `screencapture`.

A window's handle ("hwnd") is its app's process id: on a Mac you act on an app, and
its focused window is the one that counts. All positions are screen points from the
top left, the same in Accessibility, Quartz and the pictures taken here.

macOS asks the user before any of this works: Accessibility (read and click) and
Screen Recording (pictures). blocked() says so in plain words.
"""

from __future__ import annotations

import functools
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, NamedTuple

import ApplicationServices as AS
import objc
import psutil
import Quartz as Q
from AppKit import NSURL, NSRunningApplication, NSWorkspace

# -- permissions -------------------------------------------------------------------

_asked: set[str] = set()


def blocked() -> str:
    """Why Ultron can't control apps yet ("" when it can). Asks macOS to show its
    permission window the first time."""
    if AS.AXIsProcessTrusted():
        if (Q.CGSessionCopyCurrentDictionary() or {}).get("CGSSessionScreenIsLocked"):
            return (  # every app looks empty then
                "The Mac is locked, so I can't see a window or click anything. "
                "Unlock it, then ask me again."
            )
        return ""
    if "accessibility" not in _asked:
        _asked.add("accessibility")
        AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: True})
    return (
        "macOS hasn't allowed me to control apps yet. In System Settings, open Privacy "
        "& Security, then Accessibility, and switch on the app that started Ultron "
        "(usually Terminal). Then restart Ultron."
    )


def can_see_screen() -> bool:
    if Q.CGPreflightScreenCaptureAccess():
        return True
    if "screen" not in _asked:
        _asked.add("screen")
        Q.CGRequestScreenCaptureAccess()
    return False


# -- keyboard and mouse ------------------------------------------------------------

# Key codes of an ANSI keyboard (Carbon's kVK_* values).
KEYCODES = {
    "win": 55,
    "cmd": 55,
    "command": 55,
    "shift": 56,
    "alt": 58,
    "option": 58,
    "opt": 58,
    "ctrl": 59,
    "control": 59,
    "enter": 36,
    "return": 36,
    "esc": 53,
    "escape": 53,
    "tab": 48,
    "space": 49,
    "backspace": 51,
    "delete": 117,  # forward delete, as on a PC keyboard; "backspace" is the big key
    "del": 117,
    "up": 126,
    "down": 125,
    "left": 123,
    "right": 124,
    "pageup": 116,
    "pagedown": 121,
    "home": 115,
    "end": 119,
    "[": 33,
    "]": 30,
    ",": 43,
    ".": 47,
    "/": 44,
    "-": 27,
    "=": 24,
    "`": 50,
}
KEYCODES.update(
    zip(
        "abcdefghijklmnopqrstuvwxyz",
        # fmt: off
        [
            0,
            11,
            8,
            2,
            14,
            3,
            5,
            4,
            34,
            38,
            40,
            37,
            46,
            45,
            31,
            35,
            12,
            15,
            1,
            17,
            32,
            9,
            13,
            7,
            16,
            6,
        ],
        # fmt: on
        strict=True,
    )
)
KEYCODES.update(
    zip("1234567890", [18, 19, 20, 21, 23, 22, 26, 28, 25, 29], strict=True)
)
KEYCODES.update(
    {
        f"f{i}": code
        for i, code in enumerate(
            [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111], 1
        )
    }
)
_FLAGS = {
    55: Q.kCGEventFlagMaskCommand,
    56: Q.kCGEventFlagMaskShift,
    58: Q.kCGEventFlagMaskAlternate,
    59: Q.kCGEventFlagMaskControl,
}
_ESC = 53


def _post(event: Any) -> None:
    Q.CGEventPost(Q.kCGHIDEventTap, event)


def _keycode(name: str) -> int | None:
    return KEYCODES.get(name)


def _send_keys(codes: list[int]) -> None:
    """Hold the keys in order, then let go in reverse."""
    flags = 0
    for code in codes:
        flags |= _FLAGS.get(code, 0)
        event = Q.CGEventCreateKeyboardEvent(None, code, True)
        Q.CGEventSetFlags(event, flags)
        _post(event)
        time.sleep(0.005)
    for code in reversed(codes):
        flags &= ~_FLAGS.get(code, 0)
        event = Q.CGEventCreateKeyboardEvent(None, code, False)
        Q.CGEventSetFlags(event, flags)
        _post(event)


def _send_char(ch: str) -> None:
    """Type one character of any script, whatever the keyboard layout."""
    units = len(ch.encode("utf-16-le")) // 2  # an emoji is two
    for down in (True, False):
        event = Q.CGEventCreateKeyboardEvent(None, 0, down)
        Q.CGEventSetFlags(event, 0)
        Q.CGEventKeyboardSetUnicodeString(event, units, ch)
        _post(event)


def _pointer() -> tuple[int, int]:
    at = Q.CGEventGetLocation(Q.CGEventCreate(None))
    return round(at.x), round(at.y)


_held = {"left": False}


def _move(x: int, y: int) -> None:
    kind = Q.kCGEventLeftMouseDragged if _held["left"] else Q.kCGEventMouseMoved
    _post(Q.CGEventCreateMouseEvent(None, kind, (x, y), Q.kCGMouseButtonLeft))


def _button(down: bool, right: bool = False, nth: int = 1) -> None:
    """Press or let go of a mouse button. *nth*: 2 for a double click's second one."""
    if right:
        kind = Q.kCGEventRightMouseDown if down else Q.kCGEventRightMouseUp
        button = Q.kCGMouseButtonRight
    else:
        kind = Q.kCGEventLeftMouseDown if down else Q.kCGEventLeftMouseUp
        button = Q.kCGMouseButtonLeft
        _held["left"] = down
    event = Q.CGEventCreateMouseEvent(None, kind, _pointer(), button)
    Q.CGEventSetIntegerValueField(event, Q.kCGMouseEventClickState, nth)
    _post(event)


def _wheel(direction: str) -> None:
    dy = {"up": 3, "down": -3}.get(direction, 0)
    dx = {"left": 3, "right": -3}.get(direction, 0)
    _post(Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 2, dy, dx))


def esc_down() -> bool:
    return bool(Q.CGEventSourceKeyState(Q.kCGEventSourceStateHIDSystemState, _ESC))


def media_key(key: int, times: int = 1) -> None:
    """Press a keyboard's special key (play, next, brightness): NX_KEYTYPE_* values."""
    from AppKit import NSEvent, NSEventTypeSystemDefined

    make = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_  # noqa: E501
    for _ in range(times):
        for state in (0xA, 0xB):  # down, up
            event = make(
                NSEventTypeSystemDefined,
                (0, 0),
                state << 8,
                0,
                0,
                None,
                8,
                (key << 16) | (state << 8),
                -1,
            )
            _post(event.CGEvent())


# -- accessibility -----------------------------------------------------------------


def _get(el: Any, name: str) -> Any:
    err, value = AS.AXUIElementCopyAttributeValue(el, name, None)
    return value if err == 0 else None


def _many(el: Any, names: list[str]) -> list[Any]:
    """Several attributes in one call (each call is a round trip to the other app)."""
    err, values = AS.AXUIElementCopyMultipleAttributeValues(el, names, 0, None)
    if err != 0 or values is None:
        return [None] * len(names)
    return [None if _is_ax_error(v) else v for v in values]


def _is_ax_error(value: Any) -> bool:
    try:
        return AS.AXValueGetType(value) == AS.kAXValueAXErrorType
    except (TypeError, ValueError):  # a plain string, number or list
        return False


def _point(value: Any, kind: int) -> tuple[float, float] | None:
    if value is None:
        return None
    ok, got = AS.AXValueGetValue(value, kind, None)
    return (got[0], got[1]) if ok else None


class Rect(NamedTuple):
    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0


def _rect(position: Any, size: Any) -> Rect:
    at = _point(position, AS.kAXValueCGPointType)
    wh = _point(size, AS.kAXValueCGSizeType)
    if at is None or wh is None:
        return Rect()
    return Rect(round(at[0]), round(at[1]), round(at[0] + wh[0]), round(at[1] + wh[1]))


def _app(pid: int) -> Any:
    el = AS.AXUIElementCreateApplication(pid)
    AS.AXUIElementSetMessagingTimeout(el, 2.0)  # a hung app must not hang Ultron
    return el


def _app_name(pid: int) -> str:
    running = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    return str(running.localizedName() or "") if running else ""


_BROWSERS = {
    "safari",
    "google chrome",
    "microsoft edge",
    "brave browser",
    "firefox",
    "arc",
    "opera",
    "vivaldi",
    "chromium",
}


class Win:
    """An app's focused window, with the UI Automation names desktop_control uses."""

    def __init__(self, pid: int):
        self.pid = self.NativeWindowHandle = pid
        self.app = _app(pid)
        self.app_name = _app_name(pid)
        self.el = (
            _get(self.app, "AXFocusedWindow")
            or _get(self.app, "AXMainWindow")
            or next(iter(_get(self.app, "AXWindows") or []), None)
        )
        title = str(_get(self.el, "AXTitle") or "") if self.el is not None else ""
        self.Name = (
            f"{title} - {self.app_name}"
            if title and title != self.app_name
            else self.app_name
        )
        # desktop_control's word for "a browser: its page is read by other tools"
        browser = self.app_name.lower() in _BROWSERS
        self.ClassName = "Chrome_WidgetWin_1" if browser else ""

    @property
    def BoundingRectangle(self) -> Rect:  # noqa: N802 - UI Automation's name
        if self.el is None:
            return Rect()
        return _rect(*_many(self.el, ["AXPosition", "AXSize"]))

    def GetChildren(self) -> list[_Child]:  # noqa: N802
        """The sheets and dialogs open over this window."""
        found = []
        for child in _get(self.el, "AXChildren") or [] if self.el is not None else []:
            role, title = _many(child, ["AXRole", "AXTitle"])
            if role == "AXSheet":
                found.append(_Child(str(title or "dialog")))
        for w in _get(self.app, "AXWindows") or []:
            subrole, title = _many(w, ["AXSubrole", "AXTitle"])
            if subrole in ("AXDialog", "AXSystemDialog"):
                found.append(_Child(str(title or "dialog")))
        return found


class _Child(NamedTuple):
    Name: str
    ControlTypeName: str = "WindowControl"


class _Focused(NamedTuple):
    Name: str
    ControlTypeName: str
    IsPassword: bool
    BoundingRectangle: Rect


def UIAutomationInitializerInThread() -> Any:  # noqa: N802
    """Server threads have no autorelease pool of their own: without one, every read
    of another app's window would leak."""
    return objc.autorelease_pool()


def GetFocusedControl() -> _Focused | None:  # noqa: N802
    pid = _front()
    el = _get(_app(pid), "AXFocusedUIElement") if pid else None
    if el is None:
        return None
    role, subrole, position, size = _many(
        el, ["AXRole", "AXSubrole", "AXPosition", "AXSize"]
    )
    kind = {
        "AXTextField": "EditControl",
        "AXTextArea": "EditControl",
        "AXComboBox": "EditControl",
        "AXWebArea": "DocumentControl",
    }.get(str(role), "")
    return _Focused(
        _name(el), kind, subrole == "AXSecureTextField", _rect(position, size)
    )


# -- windows -----------------------------------------------------------------------


@functools.lru_cache(maxsize=256)
def _cmdline(pid: int) -> str:
    try:
        return " ".join(psutil.Process(pid).cmdline())
    except psutil.Error:
        return ""


def _ours(pid: int) -> bool:
    """Ultron's own window: the orb, the pill, the cursor or the Ultron window."""
    line = _cmdline(pid)
    return (
        pid == os.getpid()
        or "ultron.ultron_desktop" in line
        or "ultron.pilot_cursor_mac" in line
    )


def _automated(pid: int) -> bool:
    """A browser Ultron drives itself (Playwright starts it with a debugging pipe)."""
    return "--remote-debugging-pipe" in _cmdline(pid)


def _on_screen(everything: bool = False) -> list[int]:
    """Process ids that own a normal window, front to back. *everything* adds
    minimised windows and those on other Spaces. Read from the window server: unlike
    NSWorkspace it is up to date in a server without an event loop."""
    which = Q.kCGWindowListExcludeDesktopElements
    which |= (
        Q.kCGWindowListOptionAll if everything else Q.kCGWindowListOptionOnScreenOnly
    )
    pids: list[int] = []
    for w in Q.CGWindowListCopyWindowInfo(which, Q.kCGNullWindowID) or []:
        box = w.get("kCGWindowBounds") or {}
        if (
            w.get("kCGWindowLayer") == 0
            and w.get("kCGWindowAlpha", 1) > 0
            and box.get("Width", 0) >= 100
            and box.get("Height", 0) >= 60
            and w["kCGWindowOwnerPID"] not in pids
        ):
            pids.append(int(w["kCGWindowOwnerPID"]))
    return pids


def _regular(pid: int) -> bool:
    """An app with a Dock icon, not a helper."""
    running = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    return bool(running) and running.activationPolicy() == 0


def _front() -> int:
    """The app in front, skipping Ultron's own windows: the user just typed into
    those, but means the app behind them."""
    pids = _on_screen()
    return next((p for p in pids if not _ours(p)), pids[0] if pids else 0)


# What people (and the prompts, written for Windows) call things -> the Mac app.
APP_NAMES = {
    "file explorer": "finder",
    "explorer": "finder",
    "files": "finder",
    "settings": "system settings",
    "system preferences": "system settings",
    "control panel": "system settings",
    "task manager": "activity monitor",
    "notepad": "textedit",
    "calc": "calculator",
    "cmd": "terminal",
    "command prompt": "terminal",
    "powershell": "terminal",
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "chrome": "google chrome",
    "edge": "microsoft edge",
    "brave": "brave browser",
    "msedge": "microsoft edge",
}


def default_browser() -> str:
    """The name of the user's own browser, e.g. "Safari"."""
    url = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(
        NSURL.URLWithString_("https://example.com")
    )
    return Path(url.path()).stem if url else "Safari"


def _find_hwnd(want: str, alias: str = "", min_rank: int = 1) -> int | None:
    """The app called *want*, if it has a window. 4: exactly that name, 3: the name as
    a whole word ("chrome"), 1: only the window's title mentions it."""
    want = APP_NAMES.get(want, want)
    alias = APP_NAMES.get(alias, alias)
    visible = _on_screen()
    best: tuple[int, int] | None = None
    for pid in visible + [p for p in _on_screen(everything=True) if p not in visible]:
        if _ours(pid) or _automated(pid) or not _regular(pid):
            continue
        name = _app_name(pid).lower()
        if name in (want, alias):
            rank = 4
        elif re.search(rf"\b{re.escape(want)}\b", name):
            rank = 3
        elif min_rank == 1 and pid in visible and want in Win(pid).Name.lower():
            rank = 1
        else:
            continue
        if rank >= min_rank and (best is None or rank > best[0]):
            best = (rank, pid)  # front to back: a tie stays with the one in front
    return best[1] if best else None


def _windows(names: set[str]) -> list[int]:
    return [
        p
        for p in _on_screen()
        if _app_name(p).lower() in names and not _ours(p) and not _automated(p)
    ]


def _window(app: str) -> Win | None:
    want = (app or "").lower().strip().removesuffix(".app")
    if not want or want in {"active", "current", "this"}:
        pid = _front()
        return Win(pid) if pid else None
    # "Desktop title - App", as desktop_elements reports it, names the app at its end
    pid = _find_hwnd(want) or _find_hwnd(want.rsplit(" - ", 1)[-1])
    if pid is None and want in {"edge", "microsoft edge", "chrome", "browser"}:
        # The instant commands say "Edge"; here that means the user's own browser.
        pid = _find_hwnd(default_browser().lower())
    return Win(pid) if pid else None


def focus(pid: int) -> bool:
    """Bring an app and its window to the front."""
    running = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if running is None:
        return False
    win = Win(pid)
    if running.isHidden():
        running.unhide()
    if win.el is not None:
        if _get(win.el, "AXMinimized"):
            AS.AXUIElementSetAttributeValue(win.el, "AXMinimized", False)
        AS.AXUIElementPerformAction(win.el, "AXRaise")
    if not _get(win.app, "AXFrontmost"):
        AS.AXUIElementSetAttributeValue(win.app, "AXFrontmost", True)
        running.activateWithOptions_(2)  # NSApplicationActivateIgnoringOtherApps
    for _ in range(20):
        if _get(win.app, "AXFrontmost") or _front() == pid:
            return True
        time.sleep(0.05)
    return False


def _picture(win: Win) -> tuple[Any, tuple[int, int, int, int]] | None:
    """The window as it shows on screen, one pixel per point, and where that is."""
    from PIL import Image

    from ultron.server import desktop_control as dc

    r = win.BoundingRectangle
    if r.right <= r.left or r.bottom <= r.top or not can_see_screen():
        return None
    # the picture is of the screen: if another app covers it, we'd read and click that
    if not focus(win.pid):
        return None
    dc.CURSOR["hidden"] = True  # Pilot's cursor must not be in the picture
    time.sleep(0.3)
    width, height = r.right - r.left, r.bottom - r.top
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        area = f"-R{r.left},{r.top},{width},{height}"
        shot = subprocess.run(
            ["/usr/sbin/screencapture", "-x", area, path],
            capture_output=True,
            timeout=15,
        )
        if shot.returncode or not os.path.getsize(path):
            return None
        with Image.open(path) as img:  # a Retina picture has two pixels per point
            return img.convert("RGB").resize((width, height), Image.LANCZOS), tuple(r)
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        dc.CURSOR["hidden"] = False
        os.unlink(path)


# -- reading a window --------------------------------------------------------------

_KINDS = {
    "AXButton": "Button",
    "AXMenuButton": "Button",
    "AXPopUpButton": "Button",
    "AXDisclosureTriangle": "Button",
    "AXLink": "Hyperlink",
    "AXMenuItem": "MenuItem",
    "AXMenuBarItem": "MenuItem",
    "AXCheckBox": "CheckBox",
    "AXRadioButton": "RadioButton",
    "AXRow": "ListItem",
    "AXTextField": "Edit",
    "AXTextArea": "Edit",
    "AXComboBox": "ComboBox",
    "AXHeading": "Heading",
    "AXSlider": "Slider",
}
_ATTRS = [
    "AXRole",
    "AXSubrole",
    "AXTitle",
    "AXDescription",
    "AXPosition",
    "AXSize",
    "AXChildren",
    "AXValue",
]
_READ_S = 3.0  # a huge page: act on what was read by then
_MAX_NODES = 6000


def _words(value: Any) -> str:
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def _text_inside(kids: Any, depth: int = 4) -> str:
    """The first words written inside a control that has no name of its own."""
    for kid in list(kids or [])[:6]:
        role, title, about, value, more = _many(
            kid, ["AXRole", "AXTitle", "AXDescription", "AXValue", "AXChildren"]
        )
        if role in ("AXTextField", "AXTextArea"):  # Finder's file names are fields
            title = title or value
        elif role == "AXStaticText":
            title = value or title
        found = _words(title) or _words(about)
        if not found and depth > 1:
            found = _text_inside(more, depth - 1)
        if found:
            return found
    return ""


def _name(el: Any) -> str:
    title, about, hint, helps = _many(
        el, ["AXTitle", "AXDescription", "AXPlaceholderValue", "AXHelp"]
    )
    return _words(title) or _words(about) or _words(hint) or _words(helps)


def _read_tree(root: Any, box: Rect, unnamed: bool, make: Any) -> tuple[list, list]:
    """(the page's or window's items, its short texts), in reading order."""
    page: list[Any] = []  # a browser's web page comes before its tabs and toolbars
    rest: list[Any] = []
    texts: list[str] = []
    stack, seen, end = [(root, False)], 0, time.monotonic() + _READ_S
    while stack and len(page) + len(rest) < 400:
        seen += 1
        if seen > _MAX_NODES or time.monotonic() > end:
            break
        el, in_page = stack.pop()
        role, subrole, title, about, position, size, kids, value = _many(el, _ATTRS)
        if role == "AXApplication" and seen > 1:
            continue  # with no window to show, an app lists itself as its own child
        r = _rect(position, size)
        visible = (
            r.right > r.left
            and r.bottom > r.top
            and box.left <= (r.left + r.right) // 2 <= box.right
            and box.top <= (r.top + r.bottom) // 2 <= box.bottom
        )
        in_page = in_page or role == "AXWebArea"
        kind = _KINDS.get(str(role), "")
        if subrole == "AXTabButton":
            kind = "TabItem"
        if visible and role == "AXStaticText":
            words = _words(value) or _words(title)
            if words and len(words) <= 120 and any(c.isalnum() for c in words):
                if words not in texts:
                    texts.append(words)
        if visible and kind:
            password = subrole == "AXSecureTextField"
            name = _words(title) or _words(about) or _name(el)
            if not name and kind not in ("Edit", "ComboBox"):
                name = _text_inside(kids)
            into = page if in_page else rest
            if name or unnamed:
                item = make(
                    name[:200],
                    kind,
                    (r.left + r.right) // 2,
                    (r.top + r.bottom) // 2,
                    password,
                    r.right - r.left,
                    r.bottom - r.top,
                )
                if not name or not (into and into[-1].name == name):
                    into.append(item)
                elif kind != "Heading":  # a row or heading, then its own link
                    into[-1] = item
            elif password:  # never lose sight of a password box, named or not
                into.append(make("password", kind, 0, 0, True, 0, 0))
        if r.right > r.left and not visible and kind:
            continue  # scrolled away: so is everything in it
        stack += [(kid, in_page) for kid in reversed(list(kids or []))]
    return page + rest, texts


def _menus(app: Any, make: Any) -> list[Any]:
    """The menu bar's names, and the items of a menu that is open."""
    out: list[Any] = []
    bar = _get(app, "AXMenuBar")
    tops = _get(bar, "AXChildren") or [] if bar is not None else []
    for top in list(tops)[1:]:  # the first is the Apple menu
        title, position, size, selected, kids = _many(
            top, ["AXTitle", "AXPosition", "AXSize", "AXSelected", "AXChildren"]
        )
        entries = [(title, position, size)]
        if selected:
            for menu in kids or []:
                entries += [
                    _many(item, ["AXTitle", "AXPosition", "AXSize"])
                    for item in _get(menu, "AXChildren") or []
                ]
        for words, at, wh in entries:
            r = _rect(at, wh)
            if _words(words) and r.right > r.left:
                x, y = (r.left + r.right) // 2, (r.top + r.bottom) // 2
                out.append(
                    make(
                        _words(words),
                        "MenuItem",
                        x,
                        y,
                        False,
                        r.right - r.left,
                        r.bottom - r.top,
                    )
                )
    return out


_CACHE: dict[int, tuple[float, str, list[Any]]] = {}
_TTL_S = 5


def _snapshot(win: Win, fresh: bool = False, unnamed: bool = False) -> list[Any]:
    """The window's items, page first, then the menu bar."""
    from ultron.server.desktop_control import _El

    if win is None or win.el is None:
        return []
    now = time.monotonic()
    hit = _CACHE.get(win.pid)
    if hit and not fresh and not unnamed and hit[1] == win.Name:
        if now - hit[0] < _TTL_S:
            return hit[2]
    items, _ = _read_tree(win.el, win.BoundingRectangle, unnamed, _El)
    if not unnamed:  # the menu bar would cover half a screenshot in tags
        items += _menus(win.app, _El)
        _CACHE[win.pid] = (now, win.Name, items)
    return items


def _texts(win: Win, limit: int = 15) -> list[str]:
    """Short text the window shows, e.g. Calculator's display."""
    if win.el is None or win.ClassName:
        return []
    from ultron.server.desktop_control import _El

    return _read_tree(win.el, win.BoundingRectangle, False, _El)[1][:limit]


# -- for the other tools -----------------------------------------------------------


def front_app_name() -> str:
    """The name of the app in front, Ultron's own included."""
    pids = _on_screen()
    return _app_name(pids[0]) if pids else ""


def idle_seconds() -> float:
    """Time since the user last touched the keyboard or mouse."""
    return float(
        Q.CGEventSourceSecondsSinceLastEventType(
            Q.kCGEventSourceStateHIDSystemState, Q.kCGAnyInputEventType
        )
    )
