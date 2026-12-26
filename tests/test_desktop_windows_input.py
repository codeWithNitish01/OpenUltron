"""Pilot's real mouse and keys on Windows, through a stand-in for user32."""

import contextlib
import sys
from types import SimpleNamespace as NS

import pytest

if sys.platform != "win32":
    pytest.skip("the Windows primitives", allow_module_level=True)

import uiautomation as auto  # noqa: E402

from ultron.server import desktop_control as d  # noqa: E402


class User32:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*args):
            self.calls.append((name, args))
            if name == "GetCursorPos":
                args[0][0], args[0][1] = 10, 20
            return 1

        return call


@pytest.fixture
def user32(monkeypatch):
    fake = User32()
    monkeypatch.setattr(d, "_user32", fake)
    monkeypatch.setattr(d.time, "sleep", lambda _s: None)
    return fake


def test_pointer_move_and_clicks(user32):
    assert d._pointer() == (10, 20)
    d.click_at(5, 6, double=True)
    d.click_at(7, 8, right=True)
    names = [(n, a[0]) for n, a in user32.calls if n != "GetCursorPos"]
    assert names == [
        ("SetCursorPos", 5),
        *[("mouse_event", 0x0002), ("mouse_event", 0x0004)] * 2,  # left, twice
        ("SetCursorPos", 7),
        ("mouse_event", 0x0008),  # right down
        ("mouse_event", 0x0010),  # right up
    ]


def test_pilot_glides_to_its_target(user32, monkeypatch):
    monkeypatch.setattr(d, "GLIDE", True)
    d.click_at(300, 400)
    moves = [a for n, a in user32.calls if n == "SetCursorPos"]
    assert len(moves) == 31 and moves[-1] == (300, 400)  # 30 steps, then the click
    assert d.CURSOR["state"] == "click"


def test_types_any_text_as_key_events(user32, monkeypatch):
    pressed = []
    monkeypatch.setattr(d, "press", pressed.append)
    d.type_text("hé\nx", newline="shift+enter")
    sent = [n for n, _a in user32.calls if n == "SendInput"]
    assert len(sent) == 6 and pressed == ["shift+enter"]  # 3 letters, down + up


@pytest.fixture
def window(monkeypatch):
    win = NS(Name="Notepad", ClassName="Notepad", NativeWindowHandle=7)
    monkeypatch.setattr(auto, "UIAutomationInitializerInThread", contextlib.nullcontext)
    monkeypatch.setattr(d, "_window", lambda _app: win)
    monkeypatch.setattr(d, "focus", lambda _h: False)
    return win


def test_says_so_when_the_window_will_not_come_forward(window):
    assert d.execute("keys", {"keys": "f5", "app": "x"}) == (
        "I couldn't bring Notepad to the front."
    )
    assert d.run("desktop_type", {"text": "hi", "app": "x"}, "") == (
        "I couldn't bring Notepad to the front."
    )


def test_wont_look_without_permission(window, monkeypatch):
    monkeypatch.setattr(d, "_snapshot", lambda _w, fresh=False: [])
    monkeypatch.setattr(d, "_cant_look", lambda: "Allow Screen Recording first.")
    assert d._point(window, "x", {"target": "the red icon"}) == (
        "Allow Screen Recording first."
    )


def test_reads_names_and_text_through_uiautomation(window, monkeypatch):
    d._SHOWN[7] = [NS(name="Save")]
    assert d.shown_name("x", 1) == "Save" and d.shown_name("x", 2) == ""
    monkeypatch.setattr(
        auto,
        "WalkControl",
        lambda _w, maxDepth: iter(
            [(NS(ControlTypeName="TextControl", Name="Display is 42"), 1)]
        ),
    )
    assert "Display is 42" in d._texts(window)
    monkeypatch.setattr(d, "_windows", lambda _exes: [])
    assert d.switch_to_tab("github.com") is False
