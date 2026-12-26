"""Ultron's desktop features on a Mac. Nothing here clicks, types or opens a window:
events are caught before they are posted, and other apps are stand-ins."""

from __future__ import annotations

import plistlib
import sys
from types import SimpleNamespace as NS

import pytest

if sys.platform != "darwin":
    pytest.skip("macOS only", allow_module_level=True)
for _module in ("ApplicationServices", "Quartz", "Vision"):
    pytest.importorskip(_module)

import Quartz as Q  # noqa: E402

from ultron.server import assistant_tools as at  # noqa: E402
from ultron.server import desktop_control as dc  # noqa: E402
from ultron.server import desktop_mac as dm  # noqa: E402
from ultron.server import pc_control, screen_text  # noqa: E402


@pytest.fixture
def events(monkeypatch):
    sent = []
    monkeypatch.setattr(dm, "_post", sent.append)
    return sent


def _keys(events):
    field = Q.kCGKeyboardEventKeycode
    return [Q.CGEventGetIntegerValueField(e, field) for e in events]


# -- keys and mouse ----------------------------------------------------------------


def test_a_shortcut_holds_the_modifier_around_the_key(events):
    dc.press("cmd+t")
    assert _keys(events) == [55, 17, 17, 55]
    assert [Q.CGEventGetType(e) for e in events[1:3]] == [
        Q.kCGEventKeyDown,
        Q.kCGEventKeyUp,
    ]
    assert Q.CGEventGetFlags(events[0]) & Q.kCGEventFlagMaskCommand
    assert Q.CGEventGetFlags(events[1]) & Q.kCGEventFlagMaskCommand
    assert not Q.CGEventGetFlags(events[3]) & Q.kCGEventFlagMaskCommand


def test_unknown_keys_are_refused_before_anything_is_pressed(events):
    with pytest.raises(ValueError, match="Unknown key"):
        dc.press("cmd+nonsense")
    assert events == []


def test_text_goes_out_as_typed_in_any_script(events):
    dc.type_text("aé🙂")
    typed = [
        Q.CGEventKeyboardGetUnicodeString(e, 4, None, None)[1] for e in events[::2]
    ]
    assert typed == ["a", "é", "🙂"]


def test_nothing_is_sent_once_pilot_is_stopped(events, monkeypatch):
    monkeypatch.setattr(dc, "HALT", lambda: True)
    dc.press("enter")
    dc.type_text("hello")
    dc.scroll(5, 5, "down", 3)
    assert [e for e in events if Q.CGEventGetType(e) != Q.kCGEventMouseMoved] == []


def test_a_double_click_counts_to_two(events):
    dc.click_at(10, 20, double=True)
    downs = [e for e in events if Q.CGEventGetType(e) == Q.kCGEventLeftMouseDown]
    counts = [
        Q.CGEventGetIntegerValueField(e, Q.kCGMouseEventClickState) for e in downs
    ]
    assert counts == [1, 2]


def test_a_drag_moves_with_the_button_held_and_lets_go(events):
    dc.drag((0, 0), (40, 40))
    kinds = [Q.CGEventGetType(e) for e in events]
    assert Q.kCGEventLeftMouseDragged in kinds
    assert kinds[-1] == Q.kCGEventLeftMouseUp
    assert dm._held["left"] is False


# -- safety ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "combo",
    ["cmd+q", "command+w", "shift+cmd+w", "cmd+backspace", "cmd+option+esc"]
    + ["ctrl+cmd+q", "cmd+shift+q", "escape+opt+command"],
)
def test_mac_shortcuts_that_close_or_delete_need_a_yes(combo):
    assert dc._risky_combo(combo)


def test_cmd_enter_counts_as_sending():
    assert dc._canonical("command+return") in dc._SUBMIT_KEYS


def test_without_permission_it_says_what_to_switch_on(monkeypatch, events):
    monkeypatch.setattr(dm, "blocked", lambda: "Accessibility is off")
    assert dc.run("desktop_keys", {"keys": "enter"}, "") == "Accessibility is off"
    assert dc.execute("keys", {"keys": "enter", "app": ""}) == "Accessibility is off"
    assert events == []


def test_a_locked_mac_is_named_as_the_reason(monkeypatch):
    monkeypatch.setattr(dm.AS, "AXIsProcessTrusted", lambda: True)
    session = {"CGSSessionScreenIsLocked": True}
    monkeypatch.setattr(dm.Q, "CGSessionCopyCurrentDictionary", lambda: session)
    assert "locked" in dm.blocked()
    session.clear()
    assert dm.blocked() == ""


# -- reading a window --------------------------------------------------------------


def _tree(monkeypatch):
    """A window with a page: a heading, a link, a password box, a row, a hidden link."""

    def el(role, title="", box=(10, 10, 50, 20), kids=(), subrole="", value=None):
        return {
            "AXRole": role,
            "AXSubrole": subrole,
            "AXTitle": title,
            "AXPosition": box[:2],
            "AXSize": box[2:],
            "AXChildren": list(kids),
            "AXValue": value,
        }

    root = el(
        "AXWindow",
        "Window",
        (0, 0, 400, 400),
        [
            el("AXButton", "Reload"),
            el(
                "AXWebArea",
                "Page",
                (0, 40, 400, 360),
                [
                    el("AXHeading", "Results", (10, 50, 90, 20)),
                    el("AXLink", "", (10, 80, 90, 20), [el("AXStaticText", value="A")]),
                    el("AXTextField", "", (10, 110, 90, 20), (), "AXSecureTextField"),
                    el("AXLink", "Far down", (10, 900, 90, 20)),
                ],
            ),
            el("AXRow", "", (10, 380, 90, 20), [el("AXStaticText", value="Wi-Fi")]),
        ],
    )
    monkeypatch.setattr(dm, "_many", lambda e, names: [e.get(n) for n in names])
    monkeypatch.setattr(dm, "_point", lambda value, _kind: value)
    return root


def test_a_window_reads_page_first_and_only_what_shows(monkeypatch):
    root = _tree(monkeypatch)
    items, texts = dm._read_tree(root, dm.Rect(0, 0, 400, 400), False, dc._El)
    assert [(e.type, e.name) for e in items] == [
        ("Heading", "Results"),
        ("Hyperlink", "A"),
        ("Edit", "password"),
        ("Button", "Reload"),
        ("ListItem", "Wi-Fi"),
    ]
    assert texts == ["A", "Wi-Fi"]


def test_an_app_that_lists_itself_as_its_child_is_read_once(monkeypatch):
    # what macOS gives while it is locked; it took 3 s, until the time ran out
    app = {"AXRole": "AXApplication", "AXPosition": (0, 0), "AXSize": (0, 0)}
    app["AXChildren"] = [app, app]
    reads = []
    monkeypatch.setattr(
        dm, "_many", lambda e, names: reads.append(1) or [e.get(n) for n in names]
    )
    monkeypatch.setattr(dm, "_point", lambda value, _kind: value)
    assert dm._read_tree(app, dm.Rect(0, 0, 0, 0), False, dc._El) == ([], [])
    assert len(reads) == 3


def test_a_nameless_password_box_is_still_noticed(monkeypatch):
    root = _tree(monkeypatch)
    items, _ = dm._read_tree(root, dm.Rect(0, 0, 400, 400), False, dc._El)
    assert any(e.password for e in items)


def _apps(monkeypatch, visible, names):
    monkeypatch.setattr(dm, "_on_screen", lambda everything=False: visible)
    monkeypatch.setattr(dm, "_app_name", names.get)
    monkeypatch.setattr(dm, "_ours", lambda pid: pid == 1)
    monkeypatch.setattr(dm, "_automated", lambda pid: False)
    monkeypatch.setattr(dm, "_regular", lambda pid: True)
    monkeypatch.setattr(dm, "Win", lambda pid: NS(pid=pid, Name=names[pid]))


def test_apps_are_found_by_name_and_windows_names(monkeypatch):
    names = {1: "Python", 2: "Google Chrome", 3: "System Settings", 4: "Safari"}
    _apps(monkeypatch, [1, 2, 3, 4], names)
    assert dm._front() == 2  # not Ultron's own window
    assert dm._find_hwnd("chrome") == 2
    assert dm._find_hwnd("settings") == 3
    assert dm._find_hwnd("photoshop") is None


def test_edge_means_the_users_own_browser_without_edge(monkeypatch):
    _apps(monkeypatch, [2, 4], {2: "Notes", 4: "Safari"})
    monkeypatch.setattr(dm, "default_browser", lambda: "Safari")
    assert dm._window("Edge").pid == 4
    assert dm._window("Photoshop") is None


def test_ocr_finds_a_word_where_it_is_written():
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (600, 200), "white")
    font = ImageFont.truetype("Menlo.ttc", 24)
    ImageDraw.Draw(img).text((300, 100), "Save changes", fill="black", font=font)
    ((x, y, line),) = screen_text.find(screen_text.ocr(img), "Save")
    assert line == "Save changes"
    assert abs(x - 329) < 15 and abs(y - 113) < 12


# -- the other tools ---------------------------------------------------------------


def test_volume_and_media_keys(monkeypatch):
    scripts, pressed = [], []
    monkeypatch.setattr(at, "_osascript", lambda s: scripts.append(s) or "95")
    monkeypatch.setattr(dm, "blocked", lambda: "")
    monkeypatch.setattr(dm, "media_key", lambda k, n=1: pressed.append((k, n)))
    at.run("media_control", {"action": "set volume", "level": 30}, "")
    at.run("media_control", {"action": "volume_up"}, "")
    at.run("media_control", {"action": "play_pause"}, "")
    assert "output volume 30" in scripts[0]
    assert scripts[-1] == "set volume output volume 100"  # 95 + 10, capped
    assert pressed == [(16, 1)]


def test_closing_an_app_asks_first_and_never_offers_the_finder():
    assert "isn't running" in pc_control.run("close_app", {"name": "Finder"}, "")


def test_login_items_come_from_launch_agents(monkeypatch, tmp_path):
    folder = tmp_path / "Library" / "LaunchAgents"
    folder.mkdir(parents=True)
    for label in ("com.example.on", "com.example.off"):
        (folder / f"{label}.plist").write_bytes(plistlib.dumps({"Label": label}))
    monkeypatch.setattr(pc_control.Path, "home", lambda: tmp_path)
    said = '\t"com.example.off" => disabled\n'
    monkeypatch.setattr(
        pc_control.subprocess, "run", lambda *a, **k: NS(stdout=said, returncode=0)
    )
    mine = [e for e in pc_control._startup_entries() if e["scope"] == "user"]
    assert {e["name"]: e["enabled"] for e in mine} == {
        "com.example.on": True,
        "com.example.off": False,
    }


def test_system_status_works_without_a_c_drive():
    assert pc_control.run("system_status", {}, "")["disk_free_gb"] > 0
