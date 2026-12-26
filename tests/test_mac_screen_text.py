"""Reading the screen and app usage on a Mac. Nothing here looks at the real screen."""

from __future__ import annotations

import sys
from types import SimpleNamespace as NS

import pytest

from ultron.server import app_tracker, screen_text
from ultron.server import desktop_control as dc

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS")


@mac_only
@pytest.mark.parametrize("size", [12, 24])  # 12: what buttons and menus use
def test_ocr_finds_a_word_where_it_is_written(size):
    pytest.importorskip("Vision")
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (600, 200), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype("Menlo.ttc", size)
    draw.text((40, 30), "Open a file", fill="black", font=font)
    draw.text((300, 100), "Save changes", fill="black", font=font)
    left, top, right, bottom = draw.textbbox((300, 100), "Save", font=font)
    ((x, y, line),) = screen_text.find(screen_text.ocr(img), "Save")
    assert line == "Save changes"
    assert abs(x - (left + right) / 2) < 10 and abs(y - (top + bottom) / 2) < 10


@mac_only
def test_ocr_sees_a_password_label():
    pytest.importorskip("Vision")
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (400, 100), "white")
    font = ImageFont.truetype("Menlo.ttc", 14)
    ImageDraw.Draw(img).text((20, 40), "Password:", fill="black", font=font)
    assert screen_text.asks_for_secret(screen_text.ocr(img))


def test_a_retina_picture_is_measured_in_points(monkeypatch):
    """Pillow 13 returns two pixels a point: clicks landed twice as far away."""
    from PIL import Image, ImageGrab

    monkeypatch.setattr(dc, "_MAC", True)
    monkeypatch.setattr(dc, "_screen_size", lambda: (1470, 956), raising=False)
    monkeypatch.setattr(dc, "focus", lambda _hwnd: True, raising=False)
    monkeypatch.setattr(dc.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        ImageGrab, "grab", lambda bbox, **_kw: Image.new("RGB", (800, 600))
    )
    win = NS(
        NativeWindowHandle=1,
        BoundingRectangle=NS(left=100, top=50, right=500, bottom=350),
    )
    img, box = dc._picture(win)
    assert box == (100, 50, 500, 350) and img.size == (400, 300)


@pytest.fixture
def mac(monkeypatch):
    pytest.importorskip("Quartz")
    from ultron.server import mac_desktop

    now = NS(idle=0.0, session={}, apps=[(1, "Safari"), (2, "Notes")])
    quartz = NS(
        CGSessionCopyCurrentDictionary=lambda: now.session,
        CGEventSourceSecondsSinceLastEventType=lambda *_a: now.idle,
        kCGEventSourceStateHIDSystemState=1,
        kCGAnyInputEventType=0,
    )
    monkeypatch.setattr(mac_desktop, "Quartz", quartz)
    monkeypatch.setattr(mac_desktop, "_apps", lambda: now.apps)
    return now


@mac_only
def test_app_usage_counts_the_app_in_front(mac):
    assert app_tracker._foreground_app() == "Safari"


@mac_only
def test_app_usage_stops_when_nobody_is_there(mac):
    mac.idle = app_tracker.IDLE_LIMIT_S + 1
    assert app_tracker._foreground_app() is None
    mac.idle, mac.session = 0.0, {"CGSSessionScreenIsLocked": True}
    assert app_tracker._foreground_app() is None
    mac.session, mac.apps = {}, []
    assert app_tracker._foreground_app() is None
