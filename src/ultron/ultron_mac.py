"""The Ultron desktop app's macOS parts: menu bar icon, floating orb, Pilot's pill, the
Ultron window, the offline voice and "start at login".

ultron_desktop holds the app itself (listening, speaking, services, the menu) and calls
in here where Windows would use the tray, Tk, Edge, SAPI and the registry.

AppKit may only be touched from the main thread: anything other threads call goes
through mac_ui.on_main.
"""

from __future__ import annotations

import fcntl
import io
import logging
import os
import plistlib
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import objc
import pystray
import WebKit
from AppKit import (
    NSURL,
    NSAlert,
    NSAlertFirstButtonReturn,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSApplicationActivationPolicyRegular,
    NSBackingStoreBuffered,
    NSBundle,
    NSColor,
    NSFont,
    NSImage,
    NSMenu,
    NSMenuItem,
    NSOpenPanel,
    NSScreen,
    NSShadow,
    NSTextField,
    NSView,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
    NSWorkspace,
)

from ultron import mac_ui

log = logging.getLogger("ultron.desktop")
_LOCAL = ("localhost", "127.0.0.1", "::1")
_ICON = Path(__file__).with_name("server") / "static" / "pwa-512x512.png"


# -- one copy only -----------------------------------------------------------------

_lock_file: Any = None  # held for as long as the app runs


def claim(path: Path) -> bool:
    """Become the only copy. False when one is running already."""
    global _lock_file
    # Until the app can answer it (Widget.run), "open your window" must not kill it.
    signal.signal(signal.SIGUSR1, signal.SIG_IGN)
    _lock_file = open(path, "a+")  # noqa: SIM115 -- kept open: closing it lets go
    try:
        fcntl.flock(_lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    _lock_file.truncate(0)
    _lock_file.write(str(os.getpid()))
    _lock_file.flush()
    return True


def ask_running_copy_to_open(path: Path) -> None:
    try:
        os.kill(int(path.read_text()), signal.SIGUSR1)
    except (OSError, ValueError):
        log.warning("Couldn't reach the Ultron that is running", exc_info=True)


# -- start at login ----------------------------------------------------------------

LABEL = "com.openultron.desktop"


def _agent() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def set_autostart(on: bool, root: Path) -> None:
    """macOS starts what is in LaunchAgents at the next login."""
    if not on:
        _agent().unlink(missing_ok=True)
        return
    env = {"PATH": os.environ.get("PATH", "")}
    if home := os.environ.get("OPENJARVIS_HOME"):
        env["OPENJARVIS_HOME"] = home
    _agent().parent.mkdir(parents=True, exist_ok=True)
    _agent().write_bytes(
        plistlib.dumps(
            {
                "Label": LABEL,
                "ProgramArguments": [sys.executable, "-m", "ultron.ultron_desktop"],
                "WorkingDirectory": str(root),
                "EnvironmentVariables": env,
                "RunAtLoad": True,
                "ProcessType": "Interactive",
            }
        )
    )


def autostart_on() -> bool:
    return _agent().exists()


def extra_path() -> str:
    """Where Homebrew, npm and uv put programs: an app started at login or from the
    Finder doesn't get the shell's PATH."""
    home = Path.home()
    places = ["/opt/homebrew/bin", "/usr/local/bin", home / ".local/bin"]
    places += [home / ".npm-global/bin", home / ".cargo/bin"]
    return os.pathsep.join(str(p) for p in places if Path(p).is_dir())


def stop_listener(port: int) -> None:
    """Stop Ultron's own server on *port*. psutil can't list every connection on a Mac
    without administrator rights; lsof lists the user's own."""
    import psutil

    found = subprocess.run(
        ["/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
        capture_output=True,
        text=True,
    ).stdout.split()
    for pid in found:
        try:
            proc = psutil.Process(int(pid))
            if "ultron" in " ".join(proc.cmdline()):  # never another app's
                for child in proc.children(recursive=True):
                    child.terminate()
                proc.terminate()
        except psutil.Error:
            pass


# -- offline voice -----------------------------------------------------------------


class Say:
    """macOS' own voice (the `say` command): offline, and it can be cut off."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None

    def speak(self, text: str, wanted: Any) -> None:
        """Speak and wait; stops as soon as wanted() is false."""
        self.proc = subprocess.Popen(
            ["/usr/bin/say", "-r", "175"], stdin=subprocess.PIPE, text=True
        )
        self.proc.stdin.write(text)  # not an argument: a reply may start with "-"
        self.proc.stdin.close()
        while self.proc.poll() is None:
            if not wanted():
                self.stop()
            time.sleep(0.05)

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()


# -- menu bar icon -----------------------------------------------------------------


class Icon(pystray.Icon):
    """pystray's menu bar icon, safe to change from any thread and sharp on Retina."""

    def _update_icon(self) -> None:
        mac_ui.on_main(super()._update_icon)

    def _update_title(self) -> None:
        mac_ui.on_main(super()._update_title)

    def _update_menu(self) -> None:
        mac_ui.on_main(super()._update_menu)

    def _stop(self) -> None:
        mac_ui.on_main(super()._stop)

    def _assert_image(self) -> None:
        from Foundation import NSData
        from PIL import Image

        buf = io.BytesIO()
        self._icon.resize((36, 36), Image.LANCZOS).save(buf, "png")
        data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
        self._icon_image = NSImage.alloc().initWithData_(data)
        self._icon_image.setSize_((18, 18))
        self._status_item.button().setImage_(self._icon_image)


# -- the Ultron window -------------------------------------------------------------


class _WebDelegate(objc.lookUpClass("NSObject")):
    """What a browser would do around the page: links, dialogs, mic and camera."""

    def webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_(  # noqa: E501, N802
        self, _view, origin, _frame, _kind, decide
    ):  # noqa: ANN001, ANN202
        # 1 grant, 2 deny. macOS still asks the user itself the first time.
        decide(1 if origin.host() in _LOCAL else 2)

    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(  # noqa: N802
        self, _view, _config, action, _features
    ):  # noqa: ANN001, ANN202
        _open_outside(action.request().URL())  # a link that wants its own tab
        return None

    def webView_decidePolicyForNavigationAction_decisionHandler_(  # noqa: N802
        self, _view, action, decide
    ):  # noqa: ANN001, ANN202
        url, frame = action.request().URL(), action.targetFrame()
        main = frame is not None and frame.isMainFrame()
        if main and url.scheme() in ("http", "https") and url.host() not in _LOCAL:
            _open_outside(url)
            decide(0)
        else:
            decide(1)

    def webView_runJavaScriptAlertPanelWithMessage_initiatedByFrame_completionHandler_(  # noqa: E501, N802
        self, _view, message, _frame, done
    ):  # noqa: ANN001, ANN202
        _alert(message, ["OK"])
        done()

    def webView_runJavaScriptConfirmPanelWithMessage_initiatedByFrame_completionHandler_(  # noqa: E501, N802
        self, _view, message, _frame, done
    ):  # noqa: ANN001, ANN202
        done(_alert(message, ["OK", "Cancel"]))

    def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(  # noqa: N802
        self, _view, params, _frame, done
    ):  # noqa: ANN001, ANN202
        panel = NSOpenPanel.openPanel()
        panel.setAllowsMultipleSelection_(params.allowsMultipleSelection())
        done(panel.URLs() if panel.runModal() == 1 else None)

    def webViewWebContentProcessDidTerminate_(self, view):  # noqa: ANN001, ANN202, N802
        view.reload()

    def windowWillClose_(self, _note):  # noqa: ANN001, ANN202, N802
        # Closed means closed: no page left listening in the background.
        HUD.closed()


def _open_outside(url: Any) -> None:
    if url is not None and url.scheme() in ("http", "https", "mailto"):
        NSWorkspace.sharedWorkspace().openURL_(url)


def _alert(message: str, buttons: list[str]) -> bool:
    alert = NSAlert.alloc().init()
    alert.setMessageText_("Ultron")
    alert.setInformativeText_(message)
    for title in buttons:
        alert.addButtonWithTitle_(title)
    return alert.runModal() == NSAlertFirstButtonReturn


class _Hud:
    """The Ultron window: the HUD page in a window of its own, no browser needed."""

    def __init__(self) -> None:
        self.win: Any = None
        self.web: Any = None
        self.delegate: Any = None
        self.open = False  # read from any thread
        self.before_float: Any = None

    def show(self, url: str) -> None:
        if self.win is None:
            self._build()
        self.web.loadRequest_(
            WebKit.NSURLRequest.requestWithURL_(NSURL.URLWithString_(url))
        )
        self.open = True
        self.front()

    def _build(self) -> None:
        # WebKit offers a page no microphone or camera unless the program says why it
        # wants them. A packaged app has this in its Info.plist; Python's has not.
        info = NSBundle.mainBundle().infoDictionary()
        for key, why in (
            ("NSMicrophoneUsageDescription", "Ultron listens so it can answer you."),
            ("NSCameraUsageDescription", "Vision mode looks when you ask about it."),
        ):
            if key not in info:
                info[key] = why
        config = WebKit.WKWebViewConfiguration.alloc().init()
        config.setMediaTypesRequiringUserActionForPlayback_(0)  # it speaks by itself
        rect = ((0, 0), (1280, 820))
        self.web = WebKit.WKWebView.alloc().initWithFrame_configuration_(rect, config)
        self.delegate = _WebDelegate.alloc().init()
        self.web.setUIDelegate_(self.delegate)
        self.web.setNavigationDelegate_(self.delegate)
        style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        style |= NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
        self.win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, style, NSBackingStoreBuffered, False
        )
        self.win.setTitle_("Ultron")
        self.win.setBackgroundColor_(NSColor.blackColor())
        self.win.setReleasedWhenClosed_(False)
        self.win.setDelegate_(self.delegate)
        self.win.setContentView_(self.web)
        self.win.center()
        self.win.setFrameAutosaveName_("UltronHUD")

    def front(self) -> None:
        app = NSApplication.sharedApplication()
        # In the Dock and Cmd+Tab while the window is open, like any app.
        app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
        if _ICON.exists():
            app.setApplicationIconImage_(
                NSImage.alloc().initWithContentsOfFile_(str(_ICON))
            )
        if self.win.isMiniaturized():
            self.win.deminiaturize_(None)
        self.win.makeKeyAndOrderFront_(None)
        app.activateIgnoringOtherApps_(True)

    def closed(self) -> None:
        self.open = False
        self.before_float = None
        self.win.setLevel_(0)
        self.web.loadHTMLString_baseURL_("", None)
        NSApplication.sharedApplication().setActivationPolicy_(
            NSApplicationActivationPolicyAccessory
        )

    def float(self, on: bool) -> None:
        """Small, in the corner and on top of every app (vision mode), or back."""
        if not self.open or on == (self.before_float is not None):
            return
        if on:
            self.before_float = self.win.frame()
            area = (self.win.screen() or NSScreen.mainScreen()).visibleFrame()
            x = area.origin.x + area.size.width - 416
            self.win.setLevel_(mac_ui.FLOATING)
            self.win.setFrame_display_animate_(
                ((x, area.origin.y + 16), (400, 290)), True, True
            )
        else:
            self.win.setLevel_(0)
            self.win.setFrame_display_animate_(self.before_float, True, True)
            self.before_float = None


HUD = _Hud()


def show_hud(url: str) -> None:
    mac_ui.on_main(HUD.show, url)


def focus_hud() -> bool:
    if HUD.open:
        mac_ui.on_main(HUD.front)
    return HUD.open


def float_hud(on: bool) -> None:
    mac_ui.on_main(HUD.float, on)


def _main_menu() -> None:
    """Without an Edit menu, Cmd+C and Cmd+V do nothing in the window."""
    bar = NSMenu.alloc().init()
    for title, items in (
        ("Ultron", [("Hide Ultron", "hide:", "h")]),
        (
            "Edit",
            [
                ("Undo", "undo:", "z"),
                ("Redo", "redo:", "Z"),
                ("Cut", "cut:", "x"),
                ("Copy", "copy:", "c"),
                ("Paste", "paste:", "v"),
                ("Select All", "selectAll:", "a"),
            ],
        ),
        (
            "Window",
            [
                ("Minimize", "performMiniaturize:", "m"),
                ("Close", "performClose:", "w"),
            ],
        ),
    ):
        menu = NSMenu.alloc().initWithTitle_(title)
        for name, action, key in items:
            menu.addItemWithTitle_action_keyEquivalent_(name, action, key)
        holder = NSMenuItem.alloc().init()
        holder.setSubmenu_(menu)
        bar.addItem_(holder)
    NSApplication.sharedApplication().setMainMenu_(bar)


# -- the orb and Pilot's pill ------------------------------------------------------


class _OrbView(NSView):
    """The orb's picture and label. Click opens Ultron, drag moves it."""

    image = None
    owner = None
    start = None

    def drawRect_(self, _rect):  # noqa: ANN001, ANN202, N802
        if self.image is not None:
            size = self.owner.SIZE
            self.image.drawInRect_(((0, self.owner.LABEL_H), (size, size)))

    def acceptsFirstMouse_(self, _event):  # noqa: ANN001, ANN202, N802
        return True

    def mouseDown_(self, event):  # noqa: ANN001, ANN202, N802
        at, frame = event.locationInWindow(), self.window().frame()
        self.start = [at.x, at.y, frame.origin.x, frame.origin.y, False]

    def mouseDragged_(self, event):  # noqa: ANN001, ANN202, N802
        if self.start is None:
            return
        at, frame = event.locationInWindow(), self.window().frame()
        dx, dy = at.x - self.start[0], at.y - self.start[1]
        if self.start[4] or abs(dx) + abs(dy) > 4:
            self.start[4] = True
            self.window().setFrameOrigin_((frame.origin.x + dx, frame.origin.y + dy))

    def mouseUp_(self, _event):  # noqa: ANN001, ANN202, N802
        moved, self.start = bool(self.start and self.start[4]), None
        if moved:
            self.owner.moved()
        else:
            self.owner.clicked()

    def rightMouseDown_(self, event):  # noqa: ANN001, ANN202, N802
        NSMenu.popUpContextMenu_withEvent_forView_(self.owner.menu, event, self)

    def openUltron_(self, _sender):  # noqa: ANN001, ANN202, N802
        self.owner.clicked()

    def hideOrb_(self, _sender):  # noqa: ANN001, ANN202, N802
        self.owner.app.toggle_widget()


class Widget:
    """The floating orb and the main loop: ultron_desktop.Widget, drawn by AppKit."""

    SIZE = 96
    LABEL_H = 29

    def __init__(self, app: Any):
        # The module the app was made in: run with -m that is __main__, and importing
        # it by name would give a second copy with its own ports and settings.
        self.desktop = sys.modules[type(app).__module__]
        self.app = app
        self.scale = mac_ui.screen_scale()
        view = _OrbView.alloc().initWithFrame_(
            ((0, 0), (self.SIZE, self.SIZE + self.LABEL_H))
        )
        view.owner = self
        self.win, self.view = mac_ui.panel(
            self.SIZE,
            self.SIZE + self.LABEL_H,
            level=mac_ui.FLOATING,
            clicks=True,
            view=view,
        )
        self._label()
        self.menu = NSMenu.alloc().init()
        for title, action in (
            ("Open Ultron", "openUltron:"),
            ("Hide this widget", "hideOrb:"),
        ):
            item = self.menu.addItemWithTitle_action_keyEquivalent_(title, action, "")
            item.setTarget_(view)
        self._place()
        self.pil: dict[str, list] = {}
        self.frames: dict[str, list] = {}
        self.tick, self.shown = 0, None
        import threading

        threading.Thread(target=self._render, daemon=True, name="ultron-orb").start()
        self._pill_init()

    def _label(self) -> None:
        text = NSTextField.labelWithString_("ULTRON")
        text.setFont_(NSFont.boldSystemFontOfSize_(15))
        text.setTextColor_(NSColor.colorWithRed_green_blue_alpha_(1, 0.23, 0.18, 1))
        text.setAlignment_(1)  # centred
        shadow = NSShadow.alloc().init()
        shadow.setShadowColor_(NSColor.colorWithRed_green_blue_alpha_(0.1, 0, 0, 0.9))
        shadow.setShadowOffset_((0, -1))
        shadow.setShadowBlurRadius_(2)
        self.view.setWantsLayer_(True)
        text.setShadow_(shadow)
        text.setFrame_(((0, 4), (self.SIZE, 20)))
        self.view.addSubview_(text)

    def _place(self) -> None:
        """Where it was left (kept from the top left, as on Windows), if that is still
        on a screen; else the bottom right corner."""
        height = self.SIZE + self.LABEL_H
        saved = self.app.s.get("widget_pos")
        if saved:
            x, y = saved[0], mac_ui.main_height() - saved[1] - height
            for screen in NSScreen.screens():
                f = screen.frame()
                if (
                    f.origin.x <= x + self.SIZE / 2 <= f.origin.x + f.size.width
                    and f.origin.y <= y + height / 2 <= f.origin.y + f.size.height
                ):
                    self.win.setFrameOrigin_((x, y))
                    return
        area = NSScreen.screens()[0].visibleFrame()
        self.win.setFrameOrigin_(
            (area.origin.x + area.size.width - self.SIZE - 24, area.origin.y + 24)
        )

    def moved(self) -> None:
        f = self.win.frame()
        top = mac_ui.main_height() - f.origin.y - f.size.height
        self.app.s["widget_pos"] = [round(f.origin.x), round(top)]
        self.desktop.save_settings(self.app.s)

    def clicked(self) -> None:
        self.desktop.open_hud()

    def _render(self) -> None:
        """Off the main thread: all the looks take a second or two."""
        try:
            for state in self.desktop.Widget.ALPHA:
                self.pil[state] = self.desktop.orb_frames(
                    state, round(self.SIZE * self.scale)
                )
        except Exception:
            log.exception("Orb rendering failed")

    def _pill_init(self) -> None:
        from ultron import pilot_pill

        self.pill, self.pill_view = mac_ui.panel(
            pilot_pill.W, pilot_pill.H, level=mac_ui.FLOATING, clicks=False
        )
        area = NSScreen.screens()[0].visibleFrame()
        self.pill.setFrameOrigin_(
            (
                area.origin.x + (area.size.width - pilot_pill.W) / 2,
                area.origin.y + area.size.height - pilot_pill.H - 8,
            )
        )
        self.pill_shape = pilot_pill.shape(self.scale)
        self.pill_last: tuple = ()

    def _pill_frame(self) -> None:
        from ultron import pilot_pill

        status, info = self.app.pilot, self.app.pilot_info
        if not status:
            if self.pill.isVisible():
                self.pill.orderOut_(None)
                self.pill_last = ()
            return
        working = pilot_pill.mood(status) == "busy" and status != "ready"
        since = info["since"]
        secs = time.time() - since if working and since else info["took"]
        now = (status, info["step"], round(secs, 1), self.tick if working else 0)
        if now == self.pill_last:  # idle: nothing moves, nothing to draw
            return
        self.pill_last = now
        img = pilot_pill.render(status, info["step"], secs, self.tick, self.scale)
        img.putalpha(self.pill_shape)
        self.pill_view.setImage_(mac_ui.nsimage(img, self.scale))
        if not self.pill.isVisible():
            self.pill.orderFrontRegardless()

    def _frame(self) -> None:
        if self.app.done:  # quitting: the menu bar icon ends the main loop
            return
        self.tick += 1
        with mac_ui.pool():
            self._pill_frame()
            self._orb_frame()

    def _orb_frame(self) -> None:
        looks = self.desktop.Widget
        state = self.app.state or "starting"
        visible = self.app.s.get("widget", True)
        if visible != self.shown:
            self.shown = visible
            if visible:
                self.win.orderFrontRegardless()
            else:
                self.win.orderOut_(None)
        if not visible:
            return
        self.win.setAlphaValue_(looks.ALPHA[state])
        for st in (state, "idle"):  # idle stands in until this state is drawn
            if st not in self.frames and st in self.pil:
                self.frames[st] = [mac_ui.nsimage(f, self.scale) for f in self.pil[st]]
        frames = self.frames.get(state) or self.frames.get("idle")
        if frames:
            i = self.tick if state in looks.ACTIVE else self.tick // 2
            self.view.image = frames[i % len(frames)]
            self.view.setNeedsDisplay_(True)

    def run(self) -> None:
        # Asked to open by a second copy (Start Ultron while it is already running).
        signal.signal(signal.SIGUSR1, lambda *_: self.desktop.open_hud())
        _main_menu()
        self.timer = mac_ui.every(0.07, self._frame)
        NSApplication.sharedApplication().run()


def prepare() -> None:
    """Before anything is drawn: a menu bar app, no Dock icon until its window opens."""
    NSApplication.sharedApplication().setActivationPolicy_(
        NSApplicationActivationPolicyAccessory
    )
