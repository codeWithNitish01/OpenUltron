"""Password boxes and listed apps are painted out of screenshots."""

from __future__ import annotations

import sys
import threading
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")

if sys.platform == "win32":
    from ultron.server import screen_privacy as sp

WHITE, BLACK = (255, 255, 255), (0, 0, 0)


def _image():
    from PIL import Image

    return Image.new("RGB", (100, 100), WHITE)


def test_a_listed_window_and_a_password_box_are_painted(monkeypatch):
    monkeypatch.delenv("ULTRON_SCREEN_HIDE", raising=False)
    windows = [
        (1, "notepad.exe", "cloud-keys.env - Notepad", (1000, 0, 1020, 20)),
        (2, "msedge.exe", "Sign in", (1040, 0, 1100, 100)),
        (3, "KeePass.exe", "vault", (5000, 0, 5100, 100)),  # another monitor
    ]
    monkeypatch.setattr(sp, "_windows", lambda: windows)
    monkeypatch.setattr(sp, "_password_boxes", lambda hwnd: [(1050, 50, 1060, 60)])
    img = sp.cover(_image(), 1000, 0)
    assert img.getpixel((5, 5)) == BLACK  # the .env window
    assert img.getpixel((55, 55)) == BLACK  # the password box
    assert img.getpixel((30, 30)) == WHITE


def test_the_list_can_be_changed(monkeypatch):
    monkeypatch.setenv("ULTRON_SCREEN_HIDE", " Bank , ")
    assert sp.hidden_names() == ["bank"]


def test_a_window_that_fails_is_painted_whole(monkeypatch):
    monkeypatch.setattr(sp, "_windows", lambda: [(1, "a.exe", "notes", (0, 0, 50, 50))])

    def fails(hwnd):
        raise OSError

    monkeypatch.setattr(sp, "_password_boxes", fails)
    img = sp.cover(_image(), 0, 0)
    assert img.getpixel((5, 5)) == BLACK and img.getpixel((70, 70)) == WHITE


def test_a_slow_window_is_painted_whole_and_not_asked_twice(monkeypatch):
    windows = [
        (1, "slow.exe", "stuck", (0, 0, 40, 40)),
        (2, "ok.exe", "fine", (50, 50, 100, 100)),
    ]
    release, asked = threading.Event(), []

    def boxes(hwnd):
        asked.append(hwnd)
        if hwnd == 1:
            release.wait(10)
        return []

    monkeypatch.setattr(sp, "_windows", lambda: windows)
    monkeypatch.setattr(sp, "_password_boxes", boxes)
    monkeypatch.setattr(sp, "_SEARCH_LIMIT", 0.2)
    try:
        for _ in range(2):
            began = time.monotonic()
            img = sp.cover(_image(), 0, 0)
            assert time.monotonic() - began < 2
            assert img.getpixel((5, 5)) == BLACK
            assert img.getpixel((70, 70)) == WHITE
        assert asked.count(1) == 1
    finally:
        release.set()
        sp._stuck.clear()
