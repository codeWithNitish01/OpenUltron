"""macOS paths of the desktop app. The first tests run anywhere; the rest need a Mac."""

from __future__ import annotations

import os
import plistlib
import socket
import sys
import time
from pathlib import Path

import pytest

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")
mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS")


@pytest.fixture
def as_mac(monkeypatch):
    monkeypatch.setattr(ultron_desktop, "IS_WIN", False)
    monkeypatch.setattr(ultron_desktop, "IS_MAC", True)


def test_autostart_is_a_launch_agent(as_mac, monkeypatch, tmp_path):
    entry = tmp_path / "LaunchAgents" / "com.ultron.desktop.plist"
    monkeypatch.setattr(ultron_desktop, "AUTOSTART", entry)
    ultron_desktop.set_autostart(True)
    assert ultron_desktop.autostart_on()
    job = plistlib.loads(entry.read_bytes())
    assert job["Label"] == "com.ultron.desktop" and job["RunAtLoad"] is True
    assert Path(job["ProgramArguments"][-1]).is_file()  # the launcher in this repo
    ultron_desktop.set_autostart(False)
    assert not ultron_desktop.autostart_on()


def test_finds_a_mac_browser(as_mac, monkeypatch, tmp_path):
    monkeypatch.setattr(ultron_desktop.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(ultron_desktop, "_MAC_BROWSERS", ("No Such", "Test Browser"))
    assert ultron_desktop._find_browser() is None
    exe = tmp_path / "Applications/Test Browser.app/Contents/MacOS/Test Browser"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert ultron_desktop._find_browser() == exe


def test_offline_voice_uses_say_with_text_on_stdin(as_mac, monkeypatch):
    ran = []

    class Popen:
        def __init__(self, cmd, stdin):
            ran.append(cmd)
            self.stdin = self

        def write(self, data):
            ran.append(data)

        def close(self):
            pass

        def poll(self):
            return 0

    monkeypatch.setattr(ultron_desktop.subprocess, "Popen", Popen)
    mouth = ultron_desktop.Mouth.__new__(ultron_desktop.Mouth)
    mouth.gen = 0
    mouth._local("-v evil, hello", 0)
    assert ran == [["/usr/bin/say", "-f", "-"], b"-v evil, hello"]


class _Icon:
    icon = title = None
    menus = 0

    def update_menu(self):
        self.menus += 1


def test_only_the_widget_loop_touches_the_menu_bar(as_mac, monkeypatch):
    monkeypatch.setattr(ultron_desktop, "report_state", lambda _s: None)
    app = ultron_desktop.UltronApp.__new__(ultron_desktop.UltronApp)
    app.state, app.pilot, app.tray_look, app.icon = "", "", (), _Icon()
    app.mode = ""
    app._image = lambda rgb: rgb  # the real one needs Pillow
    app.set_state("hearing")  # from the ears thread
    assert app.icon.title is None
    app.sync_tray()  # from the widget's loop
    assert app.icon.title == app.TIPS["hearing"] and app.icon.menus == 1
    app.sync_tray()
    assert app.icon.menus == 1  # nothing changed: nothing drawn
    # the poll thread learns where answers come from: still only the loop draws it
    monkeypatch.setattr(
        ultron_desktop.httpx, "get", lambda *a, **k: _Reply({"mode": "local"})
    )
    app._read_mode()
    assert app.icon.title == app.TIPS["hearing"]
    app.sync_tray()
    assert app.icon.title.endswith(app.MODES["local"]) and app.icon.menus == 2


class _Reply:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def test_a_closed_hud_window_is_opened_again(as_mac, monkeypatch):
    class Alive:
        pid = 1

        def poll(self):
            return None

    started = []
    monkeypatch.setattr(ultron_desktop, "_HUD_PROC", [Alive()])
    # the launch never runs here, so it must not hold the real lock and mutex
    monkeypatch.setattr(ultron_desktop, "_acquire_hud_launch_guard", lambda: 0)
    monkeypatch.setattr(
        ultron_desktop.threading.Thread, "start", lambda self: started.append(self.name)
    )
    monkeypatch.setattr(ultron_desktop, "_raise_mac_hud", lambda _pid: True)
    ultron_desktop.open_hud()
    assert not started  # still open: only brought to the front
    monkeypatch.setattr(ultron_desktop, "_raise_mac_hud", lambda _pid: False)
    ultron_desktop.open_hud()
    assert started == ["ultron-open-hud"]


@mac_only
def test_finds_our_own_server_without_root():
    with socket.create_server(("127.0.0.1", 0)) as s:
        assert ultron_desktop._listeners(s.getsockname()[1]) == {os.getpid()}


@mac_only
def test_no_window_of_an_unknown_process():
    assert ultron_desktop._raise_mac_hud(os.getpid()) is False


@mac_only
def test_offline_voice_speaks_for_real():
    mouth = ultron_desktop.Mouth.__new__(ultron_desktop.Mouth)
    mouth.gen = 0
    start = time.time()
    mouth._local("Ultron online.", 0)
    assert time.time() - start < 30


@mac_only
def test_orb_and_menu_bar_icon_start(tmp_path):
    """The real Tk orb and the real menu-bar icon, together, in their own process."""
    import subprocess

    code = """
import faulthandler, time
from types import SimpleNamespace
from ultron import ultron_desktop as d
faulthandler.dump_traceback_later(60, exit=True)  # a hang says where
d.save_settings = d.report_state = lambda *_: None
d.Mouth = lambda s: SimpleNamespace(stop=lambda: None)
d.list_mics = lambda: []
app = d.UltronApp()
app.ears = None
def boot():
    for st in ("starting", "idle", "hearing"):
        app.set_state(st)
        time.sleep(1.5)
    print("tray:", app.icon.title, app.icon.visible, app.tray_look[0], flush=True)
    app.quit(app.icon, None)
app._boot = boot
app.run()  # Quit ends the process at once (os._exit), so nothing runs after this
"""
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=90,
        env={**os.environ, "OPENJARVIS_HOME": str(tmp_path)},
    )
    assert out.returncode == 0, out.stderr
    assert "tray: Ultron: hearing you True hearing" in out.stdout
