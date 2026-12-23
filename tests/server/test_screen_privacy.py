"""Password boxes and listed apps are painted out of screenshots."""

from __future__ import annotations

import sys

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


def test_the_list_can_be_changed_and_a_silent_window_is_skipped(monkeypatch):
    monkeypatch.setenv("ULTRON_SCREEN_HIDE", " Bank , ")
    assert sp.hidden_names() == ["bank"]
    monkeypatch.setattr(sp, "_windows", lambda: [(1, "a.exe", "notes", (0, 0, 50, 50))])

    def silent(hwnd):
        raise OSError

    monkeypatch.setattr(sp, "_password_boxes", silent)
    assert sp.cover(_image(), 0, 0).getpixel((5, 5)) == WHITE
