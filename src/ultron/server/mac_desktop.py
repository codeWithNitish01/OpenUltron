"""The macOS half of desktop_control: the same few primitives (find a window, read its
controls, move the pointer, press keys) through the Mac's Accessibility system instead
of Windows UI Automation.

desktop_control imports these names over its Windows ones, so every tool and every
safety rule (what needs a "yes", password fields) stays in one place, for both systems.

A window is known by its app's process id: on a Mac the app in front has one focused
window, and that is the one Ultron reads and clicks.
Nothing here works until the user allows Accessibility in System Settings.
"""

from __future__ import annotations

import re
import time
from types import SimpleNamespace
from typing import Any

import objc
import psutil
import Quartz
from Foundation import NSArray, NSBundle, NSString

_AX: dict[str, Any] = {}
_out = {"already_cfretained": True, "type_modifier": b"o"}
_made = {"retval": {"already_cfretained": True}}
_HI = NSBundle.bundleWithPath_(
    "/System/Library/Frameworks/ApplicationServices.framework"
)
objc.loadBundleFunctions(
    _HI,
    _AX,
    [
        ("AXIsProcessTrustedWithOptions", b"Z@"),
        ("AXUIElementCreateApplication", b"@i", "", _made),
        ("AXUIElementSetMessagingTimeout", b"i@f"),
        ("AXUIElementSetAttributeValue", b"i@@@"),
        ("AXUIElementPerformAction", b"i@@"),
        (
            "AXUIElementCopyAttributeValue",
            b"i@@^@",
            "",
            {"arguments": {2: dict(_out)}},
        ),
        (
            "AXUIElementCopyMultipleAttributeValues",
            b"i@@I^@",
            "",
            {"arguments": {3: dict(_out)}},
        ),
    ],
    False,
)
_AX_POINT: dict[str, Any] = {}
_AX_SIZE: dict[str, Any] = {}
objc.loadBundleFunctions(
    _HI, _AX_POINT, [("AXValueGetValue", b"Z@Io^{CGPoint=dd}")], False
)
objc.loadBundleFunctions(
    _HI, _AX_SIZE, [("AXValueGetValue", b"Z@Io^{CGSize=dd}")], False
)


def trusted(prompt: bool = False) -> bool:
    """May Ultron read and click other apps? *prompt* shows macOS's own question."""
    return bool(
        _AX["AXIsProcessTrustedWithOptions"]({"AXTrustedCheckOptionPrompt": prompt})
    )


# -- accessibility elements ----------------------------------------------------------


def _get(el: Any, attr: str) -> Any:
    err, value = _AX["AXUIElementCopyAttributeValue"](el, attr, None)
    return None if err else value


def _gets(el: Any, attrs: list[str]) -> list[Any]:
    """Several attributes in one call: every call is a round trip to the other app."""
    err, values = _AX["AXUIElementCopyMultipleAttributeValues"](el, attrs, 0, None)
    return [None] * len(attrs) if err or values is None else list(values)


def _text(v: Any) -> str:
    # Calculator wraps its result in invisible direction marks.
    return (
        re.sub(r"[\u200e\u200f\u2066-\u2069\ufffc]", "", v).strip()
        if isinstance(v, (str, NSString))
        else ""
    )


def _pair(getter: dict[str, Any], kind: int, v: Any) -> tuple[float, float] | None:
    if v is None:
        return None
    ok, got = getter["AXValueGetValue"](v, kind, None)
    return (got[0], got[1]) if ok else None


def _rect(pos: Any, size: Any) -> tuple[int, int, int, int]:
    """left, top, right, bottom in screen points; empty if the control has no place."""
    p, s = _pair(_AX_POINT, 1, pos), _pair(_AX_SIZE, 2, size)
    if p is None or s is None:
        return 0, 0, 0, 0
    return round(p[0]), round(p[1]), round(p[0] + s[0]), round(p[1] + s[1])


# Accessibility role -> the name desktop_control uses for it.
_KINDS = {
    "AXButton": "Button",
    "AXMenuButton": "Button",
    "AXDisclosureTriangle": "Button",
    "AXPopUpButton": "SplitButton",
    "AXLink": "Hyperlink",
    "AXMenuItem": "MenuItem",
    "AXMenuBarItem": "MenuItem",
    "AXCheckBox": "CheckBox",
    "AXRadioButton": "RadioButton",
    "AXTextField": "Edit",
    "AXTextArea": "Edit",
    "AXComboBox": "ComboBox",
    "AXRow": "ListItem",
    "AXHeading": "Heading",
}
# The window's own three buttons have no title, so "Close" would not ask first.
_WINDOW_BUTTONS = {
    "AXCloseButton": "Close",
    "AXMinimizeButton": "Minimize",
    "AXZoomButton": "Zoom",
    "AXFullScreenButton": "Full screen",
}
_READ = [
    "AXRole",
    "AXSubrole",
    "AXTitle",
    "AXDescription",
    "AXPosition",
    "AXSize",
    "AXChildren",
    "AXPlaceholderValue",
    "AXHelp",
]


def _read(el: Any) -> SimpleNamespace:
    role, sub, title, desc, pos, size, kids, hint, tip = _gets(el, _READ)
    role, sub = _text(role), _text(sub)
    kind = "TabItem" if sub == "AXTabButton" else _KINDS.get(role, "")
    name = _WINDOW_BUTTONS.get(sub) or next(
        (t for t in map(_text, (title, desc, hint, tip)) if t), ""
    )
    return SimpleNamespace(
        role=role,
        kind=kind,
        name=name,
        rect=_rect(pos, size),
        kids=list(kids) if isinstance(kids, NSArray) else [],
        password=sub == "AXSecureTextField",
    )


def _row_name(kids: list[Any], depth: int = 3) -> str:
    """A list row has no name of its own: the first text inside it (a file's name)."""
    for kid in kids[:8]:
        role, title, value, inner = _gets(
            kid, ["AXRole", "AXTitle", "AXValue", "AXChildren"]
        )
        if name := _text(title) or _text(value):
            return name[:80]
        if depth and isinstance(inner, NSArray):
            if name := _row_name(list(inner), depth - 1):
                return name
    return ""


# -- windows ---------------------------------------------------------------------------

_BROWSERS = {
    "google chrome",
    "safari",
    "microsoft edge",
    "brave browser",
    "firefox",
    "arc",
    "opera",
    "vivaldi",
    "chromium",
}
_APPS = {
    "edge": "microsoft edge",
    "chrome": "google chrome",
    "brave": "brave browser",
    "file explorer": "finder",
    "explorer": "finder",
    "settings": "system settings",
    "vs code": "code",
    "vscode": "code",
    "notepad": "textedit",
}
_READY: set[int] = set()  # apps already asked to build their accessibility tree


def _apps() -> list[tuple[int, str]]:
    """(process id, name) of the apps with a window on screen, front to back."""
    options = (
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements
    )
    seen: dict[int, str] = {}
    for w in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []:
        if w["kCGWindowLayer"] == 0:
            seen.setdefault(w["kCGWindowOwnerPID"], w.get("kCGWindowOwnerName") or "")
    return list(seen.items())


def front_app(idle_limit: float) -> str | None:
    """The app in front, Ultron's own included; None if the screen is locked or nobody
    touched the keyboard or mouse for *idle_limit* seconds. Needs no permission."""
    with objc.autorelease_pool():  # called every few seconds from a plain thread
        session = Quartz.CGSessionCopyCurrentDictionary() or {}
        idle = Quartz.CGEventSourceSecondsSinceLastEventType(
            Quartz.kCGEventSourceStateHIDSystemState, Quartz.kCGAnyInputEventType
        )
        if session.get("CGSSessionScreenIsLocked") or idle > idle_limit:
            return None
        apps = _apps()
        return (apps[0][1] or None) if apps else None


def _process(pid: int) -> str:
    """The program's own name, the same in every system language ("Calculator")."""
    try:
        return psutil.Process(pid).name().lower()
    except psutil.Error:
        return ""


def _ours(pid: int) -> bool:
    """Ultron's own window: the HUD (its own browser profile) or the orb."""
    try:
        cmd = " ".join(psutil.Process(pid).cmdline())
    except psutil.Error:
        return False
    return "hud-browser" in cmd or "ultron.ultron_desktop" in cmd


class Window:
    """What desktop_control asks of a uiautomation window control."""

    def __init__(self, pid: int, wake: bool = True):
        self.NativeWindowHandle = pid
        self.app = _AX["AXUIElementCreateApplication"](pid)
        _AX["AXUIElementSetMessagingTimeout"](self.app, 2.0)  # a frozen app
        # Chrome and Electron apps build their tree on request. The request stays on
        # for the app's life and makes Chrome's windows sluggish, so only an app Ultron
        # is about to read is asked, never one it only glanced at for its title.
        if wake and pid not in _READY:
            _READY.add(pid)
            for flag in ("AXManualAccessibility", "AXEnhancedUserInterface"):
                _AX["AXUIElementSetAttributeValue"](self.app, flag, True)
            if self.owner.lower() in _BROWSERS:
                time.sleep(0.7)
        self.el = _get(self.app, "AXFocusedWindow") or _get(self.app, "AXMainWindow")
        if self.el is None:
            windows = _get(self.app, "AXWindows")
            self.el = windows[0] if windows else None

    @property
    def owner(self) -> str:
        pid = self.NativeWindowHandle
        return dict(_apps()).get(pid) or _process(pid)

    @property
    def Name(self) -> str:  # noqa: N802 - uiautomation's name
        title = _text(_get(self.el, "AXTitle")) if self.el is not None else ""
        return title or self.owner

    @property
    def ClassName(self) -> str:  # noqa: N802 - desktop_control's test for a browser
        browser = self.owner.lower() in _BROWSERS
        return "Chrome_WidgetWin_1" if browser else ""

    @property
    def BoundingRectangle(self) -> SimpleNamespace:  # noqa: N802
        box = (0, 0, *_screen_size())
        if self.el is not None:
            box = _rect(*_gets(self.el, ["AXPosition", "AXSize"]))
        return SimpleNamespace(**dict(zip(("left", "top", "right", "bottom"), box)))

    def GetChildren(self) -> list[SimpleNamespace]:  # noqa: N802
        """The app's windows and the sheets over this one (a file picker, a prompt)."""
        kids = _get(self.el, "AXChildren") if self.el is not None else None
        sheets = [k for k in kids or [] if _get(k, "AXRole") == "AXSheet"]
        return [
            SimpleNamespace(
                Name=_text(_get(k, "AXTitle")) or "dialog",
                ControlTypeName="WindowControl",
            )
            for k in [*(_get(self.app, "AXWindows") or []), *sheets]
        ]


def _front() -> int:
    """The app in front, skipping Ultron's own: the user just typed into the HUD, but
    means the page behind it."""
    apps = [pid for pid, _name in _apps()]
    return next((pid for pid in apps if not _ours(pid)), apps[0] if apps else 0)


def _find_hwnd(want: str, alias: str, min_rank: int = 1) -> int | None:
    """The process id of the app *want*, or whose window has that title. The app itself
    beats a window that only mentions it (a browser tab "calculator - Search")."""
    alias = _APPS.get(want, alias)
    best: tuple[int, int] | None = None  # (rank, pid); the one in front wins a tie
    for pid, owner in _apps():
        if _ours(pid):
            continue
        names = {owner.lower(), _process(pid)}
        rank = 4 if alias in names else 2 if any(alias in n for n in names) else 0
        if not rank and min_rank == 1:
            title = Window(pid, wake=False).Name.lower()
            rank = 3 if title == want else 1 if want in title else 0
        if rank >= min_rank and (best is None or rank > best[0]):
            best = (rank, pid)
    return best[1] if best else None


def _window(app: str) -> Window | None:
    want = (app or "").lower().strip().removesuffix(".app")
    if not want or want in {"active", "current", "this"}:
        pid = _front()
        return Window(pid) if pid else None
    pid = _find_hwnd(want, want)
    if pid is None and want in {"edge", "microsoft edge", "browser"}:
        # The prompts say "Edge" for the user's browser: on a Mac, whichever is open.
        pid = next(iter(_windows(set())), None)
    return Window(pid) if pid else None


def _windows(_exes: set[str]) -> list[int]:
    """The user's open browsers, front to back."""
    return [p for p, name in _apps() if name.lower() in _BROWSERS and not _ours(p)]


def focus(pid: int) -> bool:
    """Bring the app's window to the front."""
    win = Window(pid)
    if win.el is not None:
        _AX["AXUIElementSetAttributeValue"](win.el, "AXMinimized", False)
        _AX["AXUIElementPerformAction"](win.el, "AXRaise")
    _AX["AXUIElementSetAttributeValue"](win.app, "AXFrontmost", True)
    for _ in range(20):
        if next(iter(_apps()), (0, ""))[0] == pid:
            return True
        time.sleep(0.05)
    return False


# -- reading a window ----------------------------------------------------------------


def _snapshot(win: Window, fresh: bool = False, unnamed: bool = False) -> list[Any]:
    """The window's items, page first, like desktop_control's own (always read anew:
    one app can swap its windows under the same process id)."""
    from ultron.server.desktop_control import _El

    box = win.BoundingRectangle
    els: list[Any] = []
    web: list[Any] = []  # a web page's links come before tabs and toolbars
    menus = _get(win.app, "AXMenuBar")
    # (element, inside the web page, inside a menu); the menu bar is read last
    stack = [(menus, False, True)] if menus is not None else []
    if win.el is not None:
        stack.append((win.el, False, False))
    seen = 0
    # ponytail: 3000 controls at most, so a huge page answers in a few seconds
    while stack and len(els) + len(web) < 400 and seen < 3000:
        el, in_page, in_menu = stack.pop()
        seen += 1
        e = _read(el)
        left, top, right, bottom = e.rect
        x, y = (left + right) // 2, (top + bottom) // 2
        on_screen = (
            right > left
            and bottom > top
            and (in_menu or (box.left <= x <= box.right and box.top <= y <= box.bottom))
        )
        in_page = in_page or e.role == "AXWebArea"
        name = e.name
        if e.kind == "ListItem" and not name and on_screen:
            name = _row_name(e.kids)
        into = web if in_page else els
        if e.kind and on_screen and (name or (unnamed and e.kind != "Heading")):
            item = _El(name, e.kind, x, y, e.password, right - left, bottom - top)
            if not name or not (into and into[-1].name == name):
                into.append(item)
            elif e.kind != "Heading":  # a row or heading, then its own link
                into[-1] = item
        # A closed menu still lists everything in it: only look inside an open one.
        if e.role == "AXMenuBarItem" and not _get(el, "AXSelected"):
            continue
        in_menu = in_menu or e.role == "AXMenu"
        stack += [(kid, in_page, in_menu) for kid in reversed(e.kids)]
    return web + els


def _texts(win: Window, limit: int = 15) -> list[str]:
    """Short text the window shows, like Calculator's result."""
    if win.ClassName or win.el is None:  # a browser page: the browser tools read it
        return []
    out: list[str] = []
    stack, seen = [win.el], 0
    while stack and seen < 400 and len(out) < limit:
        seen += 1
        role, value, kids = _gets(stack.pop(), ["AXRole", "AXValue", "AXChildren"])
        text = _text(value) if role == "AXStaticText" else ""
        if len(text) <= 120 and any(c.isalnum() for c in text) and text not in out:
            out.append(text)
        if isinstance(kids, NSArray):
            stack += reversed(list(kids))
    return out


def _focused(win: Window) -> SimpleNamespace:
    """The control that would get the keys in this window. When the app doesn't say,
    it counts as a nameless text box, so Enter in a browser asks first."""
    el = _get(win.app, "AXFocusedUIElement")
    if el is None:
        kind, name, password, rect = "Edit", "", False, (0, 0, 0, 0)
    else:
        e = _read(el)
        kind = "Document" if e.role == "AXWebArea" else e.kind
        name, password, rect = e.name, e.password, e.rect
    return SimpleNamespace(
        ControlTypeName=f"{kind}Control",
        Name=name,
        IsPassword=password,
        BoundingRectangle=SimpleNamespace(
            left=rect[0], top=rect[1], right=rect[2], bottom=rect[3]
        ),
    )


# -- real input ----------------------------------------------------------------------

_KEYS = {
    "enter": 36,
    "return": 36,
    "tab": 48,
    "space": 49,
    "backspace": 51,
    "esc": 53,
    "escape": 53,
    "delete": 117,
    "del": 117,
    "home": 115,
    "end": 119,
    "pageup": 116,
    "pagedown": 121,
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
    **{
        f"f{i}": code
        for i, code in enumerate(
            (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111), 1
        )
    },
}
_FLAGS = {
    "shift": Quartz.kCGEventFlagMaskShift,
    "ctrl": Quartz.kCGEventFlagMaskControl,
    "control": Quartz.kCGEventFlagMaskControl,
    "alt": Quartz.kCGEventFlagMaskAlternate,
    "option": Quartz.kCGEventFlagMaskAlternate,
    "opt": Quartz.kCGEventFlagMaskAlternate,
    "cmd": Quartz.kCGEventFlagMaskCommand,
    "command": Quartz.kCGEventFlagMaskCommand,
    "win": Quartz.kCGEventFlagMaskCommand,
}
# Where each letter sits on a US keyboard, for layouts without Latin letters.
_US = dict(
    zip(
        "asdfhgzxcvbqweryt123465=97-80]ou[ip" + "lj'k;\\,/nm.",
        [*range(10), *range(11, 36), *range(37, 48)],
        strict=True,
    )
)


def _key_event(code: int, down: bool) -> Any:
    return Quartz.CGEventCreateKeyboardEvent(None, code, down)


def _letter_code(ch: str) -> int | None:
    """The key that types *ch* on the user's own layout: on a French keyboard the US
    position of A is Q, and Cmd+Q would quit the app instead of selecting all."""
    for code in range(51):
        if code in (10, 36, 48, 49):
            continue
        _n, typed = Quartz.CGEventKeyboardGetUnicodeString(
            _key_event(code, True), 4, None, None
        )
        if typed == ch:
            return code
    return _US.get(ch)


def _plan(combo: str) -> tuple[int, int]:
    """'ctrl+shift+t' -> (key code, modifier flags). Models write Windows shortcuts, so
    Ctrl with a letter or Enter becomes Cmd."""
    keys = [k.strip().lower() for k in combo.split("+") if k.strip()]
    mods, rest = [k for k in keys if k in _FLAGS], [k for k in keys if k not in _FLAGS]
    if len(rest) != 1:
        raise ValueError(f"Unknown key: {combo}")
    key = rest[0]
    code = _KEYS.get(key)
    if code is None:
        code = _letter_code(key) if len(key) == 1 else None
    if code is None:
        raise ValueError(f"Unknown key: {key}")
    if len(key) == 1 or key in ("enter", "return"):
        mods = ["cmd" if m in ("ctrl", "control") else m for m in mods]
    flags = 0
    for m in mods:
        flags |= _FLAGS[m]
    return code, flags


def press(combo: str) -> None:
    """Press e.g. 'f12', 'cmd+shift+t' with real key events."""
    code, flags = _plan(combo)
    for down in (True, False):
        event = _key_event(code, down)
        Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.02)


def _type_char(ch: str) -> None:
    for down in (True, False):
        event = _key_event(0, down)
        Quartz.CGEventSetFlags(event, 0)
        Quartz.CGEventKeyboardSetUnicodeString(
            event, len(ch.encode("utf-16-le")) // 2, ch
        )
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def _pointer() -> tuple[int, int]:
    at = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return round(at.x), round(at.y)


def _mouse(kind: int, x: int, y: int, button: int = 0, count: int = 0) -> None:
    event = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), button)
    if count:
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, count)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def _move(x: int, y: int) -> None:
    _mouse(Quartz.kCGEventMouseMoved, x, y)


def _click(x: int, y: int, double: bool, right: bool) -> None:
    down, up, button = (
        (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, 1)
        if right
        else (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, 0)
    )
    for count in range(1, 3 if double else 2):
        _mouse(down, x, y, button, count)
        _mouse(up, x, y, button, count)
        time.sleep(0.05)


def wheel(direction: str) -> None:
    """One wheel step: 3 lines, like a Windows notch."""
    lines = {"up": (3, 0), "down": (-3, 0), "left": (0, 3), "right": (0, -3)}
    v, h = lines[direction]
    event = Quartz.CGEventCreateScrollWheelEvent(
        None, Quartz.kCGScrollEventUnitLine, 2, v, h
    )
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def drag(start: tuple[int, int], end: tuple[int, int], halt: Any) -> None:
    """Hold the left button from *start* to *end*, in 20 steps: apps ignore a drag
    that jumps. The button is let go even when *halt* stops it on the way."""
    x, y = int(start[0]), int(start[1])
    _move(x, y)
    time.sleep(0.1)
    _mouse(Quartz.kCGEventLeftMouseDown, x, y)
    try:
        for i in range(1, 21):
            if halt():
                return
            x = int(start[0] + (end[0] - start[0]) * i / 20)
            y = int(start[1] + (end[1] - start[1]) * i / 20)
            _mouse(Quartz.kCGEventLeftMouseDragged, x, y)
            time.sleep(0.02)
        time.sleep(0.1)
    finally:
        _mouse(Quartz.kCGEventLeftMouseUp, x, y)


def esc_down() -> bool:
    return bool(
        Quartz.CGEventSourceKeyState(Quartz.kCGEventSourceStateHIDSystemState, 53)
    )


def _screen_size() -> tuple[int, int]:
    size = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size
    return round(size.width), round(size.height)


def _cant_look() -> str:
    """Why Ultron can't take a picture of a window, or "" when it can."""
    if Quartz.CGPreflightScreenCaptureAccess():
        return ""
    Quartz.CGRequestScreenCaptureAccess()  # shows macOS's own question
    return (
        "macOS needs your OK before I can look at the screen: in System Settings, "
        "Privacy & Security, Screen Recording, switch on the app you started Ultron "
        "from."
    )


class uiautomation:  # noqa: N801 - stands in for the Windows package of that name
    """The two calls desktop_control makes on the uiautomation package itself."""

    ControlFromHandle = Window

    class UIAutomationInitializerInThread:
        def __enter__(self) -> None: ...

        def __exit__(self, *_exc: object) -> None: ...
