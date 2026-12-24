"""Pilot on a Mac. The safety rules are checked on every system; the rest drives real
apps through the Accessibility system and needs a Mac that allows it."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import subprocess
import sys
import time
from types import ModuleType

import psutil
import pytest

MAC = sys.platform == "darwin"
_PRIMITIVES = (
    "_cant_look _click _find_hwnd _focused _move _pointer _screen_size _snapshot "
    "_texts _type_char _window _windows drag focus press uiautomation wheel"
).split()


@pytest.fixture
def mac_dc(monkeypatch):
    """desktop_control as a Mac loads it, on stand-in primitives."""
    fake = ModuleType("ultron.server.mac_desktop")
    for name in _PRIMITIVES:
        setattr(fake, name, None)

    class _Auto:
        class UIAutomationInitializerInThread:
            def __enter__(self): ...

            def __exit__(self, *_a): ...

    fake.uiautomation = _Auto
    monkeypatch.setitem(sys.modules, "ultron.server.mac_desktop", fake)
    monkeypatch.setattr("ultron.server.mac_desktop", fake, raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    spec = importlib.util.find_spec("ultron.server.desktop_control")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    "combo",
    "cmd+w command+w win+w w+cmd ctrl+w cmd+q ctrl+cmd+q shift+cmd+q cmd+backspace "
    "cmd+delete option+cmd+esc cmd+shift+backspace cmd+shift+d delete".split(),
)
def test_mac_shortcuts_that_close_or_delete_ask_first(mac_dc, combo):
    assert all(mac_dc._risky_combo(k) for k in mac_dc._RISKY_KEYS)
    out = mac_dc.run("desktop_keys", {"keys": combo}, "")
    assert out["action"] == "keys" and "Say yes" in out["confirm"]


@pytest.mark.parametrize("combo", ["cmd+t", "cmd+c", "tab", "cmd+shift+t", "pagedown"])
def test_harmless_mac_shortcuts_run(mac_dc, monkeypatch, combo):
    pressed = []
    monkeypatch.setattr(mac_dc, "execute", lambda _a, args: pressed.append(args))
    mac_dc.run("desktop_keys", {"keys": combo}, "")
    assert pressed == [{"keys": combo, "app": ""}]


def _screen(mac_dc, monkeypatch, focused, controls=(), browser=True):
    from types import SimpleNamespace as NS

    win = NS(
        Name="Page",
        ClassName="Chrome_WidgetWin_1" if browser else "",
        NativeWindowHandle=1,
        GetChildren=lambda: [],
    )
    ran = []
    monkeypatch.setattr(mac_dc, "_window", lambda _app: win)
    monkeypatch.setattr(mac_dc, "_focused", lambda _win: focused)
    monkeypatch.setattr(mac_dc, "_snapshot", lambda *_a, **_k: list(controls))
    monkeypatch.setattr(mac_dc, "focus", lambda _h: True)
    monkeypatch.setattr(mac_dc, "press", lambda k: ran.append(k))
    monkeypatch.setattr(mac_dc, "_type_char", lambda c: ran.append(c))
    return ran


@pytest.mark.parametrize("combo", ["enter", "cmd+enter", "return+cmd", "control+enter"])
def test_enter_in_a_post_box_asks_first(mac_dc, monkeypatch, combo):
    from types import SimpleNamespace as NS

    box = NS(ControlTypeName="EditControl", Name="Post text", IsPassword=False)
    ran = _screen(mac_dc, monkeypatch, box)
    out = mac_dc.run("desktop_keys", {"keys": combo}, "")
    assert "Post text" in out["confirm"] and ran == []


def test_never_types_into_a_password_field(mac_dc, monkeypatch):
    from types import SimpleNamespace as NS

    box = NS(ControlTypeName="EditControl", Name="", IsPassword=True)
    ran = _screen(mac_dc, monkeypatch, box)
    out = mac_dc.run("desktop_type", {"text": "hunter2"}, "")
    assert "password" in out and ran == []


@pytest.mark.parametrize("name", ["Close", "Move to Trash", "Empty Trash", "Send"])
def test_risky_buttons_ask_first(mac_dc, monkeypatch, name):
    item = mac_dc._El(name, "Button", 5, 5, False)
    ran = _screen(mac_dc, monkeypatch, None, [item])
    out = mac_dc.run("desktop_click", {"name": name}, "")
    assert out["action"] == "click" and ran == []


def test_pilot_explains_the_missing_permission(monkeypatch):
    from ultron.server import pilot_mode
    from ultron.server import ultron_brain as b

    fake = ModuleType("ultron.server.mac_desktop")
    asked = []
    fake.trusted = lambda prompt=False: asked.append(prompt) and False
    monkeypatch.setitem(sys.modules, "ultron.server.mac_desktop", fake)
    monkeypatch.setattr("ultron.server.mac_desktop", fake, raising=False)
    monkeypatch.setattr(b.sys, "platform", "darwin")
    monkeypatch.delenv("ULTRON_DISABLE_DESKTOP_CONTROL", raising=False)
    monkeypatch.setitem(pilot_mode.STATE, "on", False)
    assert "Accessibility" in b._pilot(True)
    assert asked == [True] and not pilot_mode.STATE["on"]
    assert not b.desktop_control_enabled() and asked == [True, False]


# -- on a real Mac ---------------------------------------------------------------------

if MAC:
    mac = pytest.importorskip("ultron.server.mac_desktop")
    from ultron.server import desktop_control as dc
# These open Calculator and TextEdit and type into them with the real mouse and keys,
# so on someone's own Mac they would take it over mid-work: GitHub's Macs run them, and
# a person only when asking for it with ULTRON_REAL_MAC=1.
_ASKED = bool(os.environ.get("GITHUB_ACTIONS") or os.environ.get("ULTRON_REAL_MAC"))
real = pytest.mark.skipif(
    not MAC or not _ASKED or not mac.trusted(),
    reason="takes over the Mac: set ULTRON_REAL_MAC=1 on one that allows Accessibility",
)
mac_only = pytest.mark.skipif(not MAC, reason="needs macOS")


def test_esc_stops_mac_key_presses(mac_dc, monkeypatch):
    pressed = []
    monkeypatch.setattr(mac_dc, "_mac_press", pressed.append)
    mac_dc.press("cmd+t")
    monkeypatch.setattr(mac_dc, "HALT", lambda: True)
    mac_dc.press("cmd+w")
    assert pressed == ["cmd+t"]


def test_esc_stops_a_mac_scroll_and_drag(mac_dc, monkeypatch):
    turns, drags = [], []
    monkeypatch.setattr(mac_dc, "_move", lambda x, y: None)
    monkeypatch.setattr(mac_dc, "_mac_wheel", turns.append)
    monkeypatch.setattr(mac_dc, "_mac_drag", lambda a, b, halt: drags.append(halt()))
    stop = iter([False, False, True])
    monkeypatch.setattr(mac_dc, "HALT", lambda: next(stop, True))
    mac_dc.scroll(5, 5, "down", 10)
    assert turns == ["down", "down"]  # Esc on the third step
    mac_dc.drag((0, 0), (9, 9))
    assert drags == [True]  # the Mac drag is handed Pilot's stop switch


@mac_only
def test_key_plan():
    cmd, shift, ctrl = (mac._FLAGS[k] for k in ("cmd", "shift", "ctrl"))
    assert mac._plan("ctrl+t") == mac._plan("cmd+t")
    assert mac._plan("cmd+shift+t")[1] == cmd | shift
    assert mac._plan("ctrl+tab") == (48, ctrl)  # the next tab, on a Mac too
    assert mac._plan("escape") == (53, 0)
    for bad in ("", "cmd", "cmd+nope", "a+b"):
        with pytest.raises(ValueError):
            mac._plan(bad)


def _running(app: str) -> set[int]:
    return {p.pid for p in psutil.process_iter(["name"]) if p.info["name"] == app}


def _close_new(app: str, before: set[int]) -> None:
    """Quit only the copy this test started: one the user already had stays open."""
    for pid in _running(app) - before:
        with contextlib.suppress(psutil.Error):
            psutil.Process(pid).terminate()


def _open(app: str, *args: str) -> set[int]:
    """Open *app*; returns the copies that were running before, for _close_new."""
    before = _running(app)
    subprocess.run(["open", "-a", app, *args], check=True)
    for _ in range(100):
        win = dc._window(app)
        if win is not None and win.el is not None:
            time.sleep(1)
            return before
        time.sleep(0.2)
    pytest.fail(f"{app} did not open; on screen: {mac._apps()}")


@real
def test_calculator_by_keys_and_clicks():
    before = _open("Calculator")
    try:
        dc.run("desktop_keys", {"keys": "escape", "app": "Calculator"}, "")
        dc.run("desktop_type", {"text": "12+30=", "app": "Calculator"}, "")
        time.sleep(1)
        page = dc.run("desktop_elements", {"app": "Calculator"}, "")["page"]
        assert any("42" in t for t in page.get("text", [])), page
        seven = next(e for e in page["elements"] if e.endswith(" 7") or "Seven" in e)
        n = int(seven[1:].split()[0])
        out = dc.run("desktop_click", {"id": n, "app": "Calculator"}, "")
        assert out.startswith("Clicked"), out
        time.sleep(0.5)
        page = dc.run("desktop_elements", {"app": "Calculator"}, "")["page"]
        assert any("7" in t for t in page.get("text", [])), page
        close = dc.run("desktop_click", {"name": "Close", "app": "Calculator"}, "")
        assert close["action"] == "click"  # asks first
    finally:
        _close_new("Calculator", before)


@real
def test_types_any_script_into_textedit(tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("")
    before = _open("TextEdit", str(note))
    try:
        text = "Grüße, नमस्ते, 你好, привет 👋"
        out = dc.run("desktop_type", {"text": text, "app": "note.txt"}, "")
        assert out.startswith("Typed"), out
        dc.run("desktop_keys", {"keys": "ctrl+s", "app": "note.txt"}, "")
        for _ in range(30):
            if note.read_text(encoding="utf-8"):
                break
            time.sleep(0.2)
        assert note.read_text(encoding="utf-8").strip() == text
    finally:
        _close_new("TextEdit", before)


@real
def test_pointer_and_double_esc():
    from ultron.server import pilot_mode

    mac._move(200, 300)
    time.sleep(0.2)
    assert pilot_mode._cursor_pos() == (200, 300)
    assert pilot_mode._esc_down() is False


def test_desktop_control_is_off_when_it_cant_work(monkeypatch):
    from ultron.server import pilot_mode
    from ultron.server import ultron_brain as b

    monkeypatch.setenv("ULTRON_DISABLE_DESKTOP_CONTROL", "1")
    assert not b.desktop_control_enabled()
    monkeypatch.delenv("ULTRON_DISABLE_DESKTOP_CONTROL")
    monkeypatch.setattr(b.sys, "platform", "darwin")
    monkeypatch.setitem(sys.modules, "ultron.server.mac_desktop", None)
    # an earlier test on a Mac may have loaded it: hide that copy too
    monkeypatch.delattr("ultron.server.mac_desktop", raising=False)
    assert not b.desktop_control_enabled()  # installed without the desktop extras
    monkeypatch.setattr(b.sys, "platform", "linux")
    monkeypatch.setitem(pilot_mode.STATE, "on", False)
    assert "not supported here" in b._pilot(True)


@mac_only
def test_finding_an_app_by_title_leaves_the_others_alone(monkeypatch):
    """Asking every app on screen to build its tree (to read one title) left Chrome's
    windows sluggish until it was quit: only the app Ultron reads is asked."""
    calls = []
    ax = dict(mac._AX)
    ax["AXUIElementCreateApplication"] = lambda pid: pid
    ax["AXUIElementSetMessagingTimeout"] = lambda *_a: 0
    ax["AXUIElementSetAttributeValue"] = lambda el, flag, _v: calls.append((el, flag))
    monkeypatch.setattr(mac, "_AX", ax)
    monkeypatch.setattr(mac, "_READY", set())
    monkeypatch.setattr(mac, "_get", lambda el, attr: None)
    monkeypatch.setattr(mac, "_apps", lambda: [(11, "Google Chrome"), (22, "Notes")])
    monkeypatch.setattr(mac, "_ours", lambda pid: False)
    monkeypatch.setattr(mac, "_process", lambda pid: "")
    assert mac._find_hwnd("my budget", "my budget") is None
    assert calls == []
    mac.Window(22)  # the one it is about to read
    assert {el for el, _f in calls} == {22}
