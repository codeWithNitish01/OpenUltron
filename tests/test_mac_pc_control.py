"""PC control on a Mac: clipboard, volume, power, status. Fakes run anywhere."""

from __future__ import annotations

import subprocess
import sys
import time
from types import SimpleNamespace as NS

import psutil
import pytest

from ultron.server import assistant_tools as at
from ultron.server import pc_control as pc

mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS")


@pytest.fixture
def ran(monkeypatch):
    calls = []

    def run(cmd, **_kw):
        calls.append(cmd)
        return NS(stdout="copied", returncode=0)

    monkeypatch.setattr(at, "_MAC", True)
    monkeypatch.setattr(at.subprocess, "run", run)
    monkeypatch.setattr(at.subprocess, "Popen", run)
    return calls


def test_volume_and_mute(ran):
    at.run("media_control", {"action": "volume_up"}, "")
    at.run("media_control", {"action": "mute"}, "")
    assert ran[0][:2] == ["osascript", "-e"] and ran[0][2].endswith("+ 10)")
    assert "output muted not" in ran[1][2]


def test_clipboard_lock_brightness(ran):
    assert "copied" in str(at.run("read_clipboard", {}, "what did I copy, clipboard"))
    assert "Screen off" in at.run("lock_pc", {}, "")
    assert "can't change the brightness" in at.run("set_brightness", {"level": 5}, "")
    assert [c[0] for c in ran] == ["pbpaste", "pmset"]


def test_play_pause_presses_the_macs_media_key(ran, monkeypatch):
    posted = []

    def media_event(kind, _at, flags, _time, _win, _ctx, subtype, data1, _data2):
        return NS(CGEvent=lambda: (kind, flags, subtype, data1))

    appkit = NS(
        NSEvent=NS(
            otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_=media_event
        )
    )
    quartz = NS(kCGHIDEventTap=0, CGEventPost=lambda tap, ev: posted.append((tap, ev)))
    monkeypatch.setitem(sys.modules, "AppKit", appkit)
    monkeypatch.setitem(sys.modules, "Quartz", quartz)
    at.run("media_control", {"action": "play_pause"}, "")
    play = 16  # NX_KEYTYPE_PLAY
    assert posted == [
        (0, (14, 0xA00, 8, play << 16 | 0xA00)),  # key down
        (0, (14, 0xB00, 8, play << 16 | 0xB00)),  # key up
    ]
    assert ran == []  # not through osascript


@pytest.mark.parametrize("action", ["sleep", "restart", "shut down"])
def test_power_still_asks_then_uses_the_mac_way(ran, action):
    ask = at.run("power", {"action": action}, "")
    assert "Say yes" in ask["confirm"] and ran == []
    at.execute(ask["action"], ask["args"])
    assert len(ran) == 1 and ran[0][0] in ("pmset", "osascript")


def test_temp_cleaning_never_means_the_current_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("TEMP", raising=False)  # as on macOS and Linux
    monkeypatch.chdir(tmp_path)
    assert pc.Path("") not in pc._temp_dirs()
    assert tmp_path not in [d.resolve() for d in pc._temp_dirs()]


def test_startup_apps_say_where_to_look(monkeypatch):
    monkeypatch.setattr(pc, "os", NS(name="posix"))
    for tool in ("startup_apps", "set_startup_app"):
        assert "Login Items" in pc.run(tool, {"name": "x"}, "")


@pytest.mark.parametrize("name", ["Finder", "Dock", "python3.12", "loginwindow"])
def test_the_macs_own_processes_are_never_closed(monkeypatch, name):
    proc = NS(info={"name": name, "username": "me"})
    monkeypatch.setattr(psutil, "process_iter", lambda _attrs: [proc])
    assert pc._match_processes(name) == []


@mac_only
def test_clipboard_and_volume_for_real():
    text = "Grüße 你好 👋"
    subprocess.run(
        ["pbcopy"], input=text.encode(), check=True, env={"LC_CTYPE": "UTF-8"}
    )
    assert at._clipboard() == text
    at.run("media_control", {"action": "volume_down"}, "")
    at.run("media_control", {"action": "play_pause"}, "")


def test_system_status_reads_this_computer():
    status = pc.run("system_status", {}, "")
    assert status["disk_c_free_gb"] > 0 and status["top_apps_by_memory"]


def test_cleaning_temp_files_only_touches_old_plain_files(monkeypatch, tmp_path):
    import os

    old = 1_000_000_000  # 2001

    def make(name, when=old):
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 10)
        os.utime(p, (when, when))
        return p

    gone = [make("old.tmp"), make("sub/old.log")]
    kept = [make(".hidden"), make(".cache/old.tmp"), make("new.tmp", when=time.time())]
    if hasattr(os, "mkfifo"):  # like an app's socket: not a plain file
        os.mkfifo(tmp_path / "app.pipe")
        os.utime(tmp_path / "app.pipe", (old, old))
        kept.append(tmp_path / "app.pipe")
    monkeypatch.setattr(pc, "_temp_dirs", lambda: [tmp_path])

    asked = pc.run("clean_temp_files", {}, "")
    assert asked["confirm"].startswith("I can delete 2 temp files")
    assert pc.execute("clean_temp", {}).startswith("Done. Deleted 2 temp files")
    assert not any(p.exists() for p in gone) and all(p.exists() for p in kept)
