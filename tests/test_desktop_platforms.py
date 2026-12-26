"""The desktop app's choices per system, with stand-ins: they run on any OS."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType
from types import SimpleNamespace as NS

import psutil
import pytest

d = pytest.importorskip("ultron.ultron_desktop")


def _on(monkeypatch, system: str) -> None:
    monkeypatch.setattr(d, "IS_WIN", system == "win")
    monkeypatch.setattr(d, "IS_MAC", system == "mac")


@pytest.mark.parametrize("system", ["win", "mac", "linux"])
def test_adds_the_right_folders(monkeypatch, tmp_path, system):
    _on(monkeypatch, system)
    monkeypatch.setattr(d, "KEYS", tmp_path / "none.env")
    monkeypatch.setenv("PATH", "start")
    d.load_env()
    assert ("homebrew" in d.os.environ["PATH"]) == (system == "mac")


@pytest.mark.parametrize("installed", [True, False])
def test_starts_omniroute_only_when_installed(monkeypatch, tmp_path, installed):
    started = []
    monkeypatch.setattr(d, "HOME_DIR", tmp_path)
    monkeypatch.setattr(d, "_uses_local_omniroute", lambda: True)
    monkeypatch.setattr(d, "_port_open", lambda _p: False)
    monkeypatch.setattr(d, "_omniroute_cmd", lambda: "omni" if installed else None)
    monkeypatch.setattr(d.subprocess, "Popen", lambda cmd, **_k: started.append(cmd))

    class Enough(Exception):
        pass

    def enough():
        raise Enough

    monkeypatch.setattr(d, "_api_port", enough)
    with pytest.raises(Enough):  # the rest of the start is tested elsewhere
        d.ensure_services()
    assert started == ([["omni", "--no-open"]] if installed else [])
    d._CHILDREN.clear()


def _conn(port, pid=1):
    return NS(laddr=NS(port=port), status=psutil.CONN_LISTEN, pid=pid)


@pytest.mark.parametrize("system", ["win", "mac"])
def test_finds_whoever_listens_on_a_port(monkeypatch, system):
    _on(monkeypatch, system)

    class Proc:
        def __init__(self, pid, fail=False):
            self.pid, self.fail = pid, fail

        def net_connections(self, _kind):
            if self.fail:
                raise psutil.AccessDenied()
            return [_conn(8000, self.pid)]

    monkeypatch.setattr(psutil, "net_connections", lambda _k: [_conn(8000, 7)])
    monkeypatch.setattr(psutil, "process_iter", lambda: [Proc(7), Proc(9, True)])
    assert d._listeners(8000) == {7}


def test_stops_only_our_own_server(monkeypatch):
    stopped = []

    class Proc:
        def __init__(self, cmd, name):
            self.cmd, self.name = cmd, name

        def cmdline(self):
            return self.cmd

        def parents(self):
            return [Proc(["python", "-m", "ultron.cli"], "launcher")]

        def children(self, recursive):
            return [Proc(["agent"], "child")]

        def terminate(self):
            stopped.append(self.name)

    procs = {1: Proc(["python", "-m", "ultron.cli", "serve"], "server"), 2: None}

    def process(pid):
        if procs[pid] is None:
            raise psutil.NoSuchProcess(pid)
        return procs[pid]

    monkeypatch.setattr(d, "_listeners", lambda _port: [1, 2])
    monkeypatch.setattr(psutil, "Process", process)
    d.stop_server()
    assert stopped == ["launcher", "child", "server"]


def test_linux_autostart_entry(monkeypatch, tmp_path):
    _on(monkeypatch, "linux")
    monkeypatch.setattr(d, "AUTOSTART", tmp_path / "autostart" / "ultron.desktop")
    d.set_autostart(True)
    assert "ultron.ultron_desktop" in d.AUTOSTART.read_text()
    d.set_autostart(False)
    assert not d.AUTOSTART.exists()


def test_offline_voice_on_linux(monkeypatch):
    _on(monkeypatch, "linux")
    mouth = d.Mouth.__new__(d.Mouth)
    mouth.gen = 0
    monkeypatch.setattr(d.shutil, "which", lambda _n: None)
    mouth._local("hello", 0)  # no espeak-ng: nothing to run, no crash

    class Speaking:
        stopped = False

        def __init__(self, cmd, stdin):
            self.stdin = NS(write=lambda _b: None, close=lambda: None)
            mouth.gen = 1  # interrupted while it talks

        def poll(self):
            return None

        def terminate(self):
            Speaking.stopped = True

    class Done(Speaking):
        def __init__(self, cmd, stdin):
            self.stdin, self.polls = (
                NS(write=lambda _b: None, close=lambda: None),
                [0, None],
            )

        def poll(self):
            return self.polls.pop()

    monkeypatch.setattr(d.shutil, "which", lambda n: f"/usr/bin/{n}")
    monkeypatch.setattr(d.subprocess, "Popen", Speaking)
    mouth._local("hello", 0)
    assert Speaking.stopped
    monkeypatch.setattr(d.subprocess, "Popen", Done)
    monkeypatch.setattr(d.time, "sleep", lambda _s: None)
    mouth.gen = 0
    mouth._local("hello", 0)  # speaks to the end


@pytest.mark.parametrize("system", ["win", "mac"])
def test_picks_a_real_microphone(monkeypatch, system):
    _on(monkeypatch, system)
    devices = [
        {"name": "Stereo Mix", "max_input_channels": 2, "hostapi": 0},
        {"name": "USB Mic", "max_input_channels": 1, "hostapi": 0},
        {"name": "Speakers", "max_input_channels": 0, "hostapi": 0},
    ]
    sd = ModuleType("sounddevice")
    sd.default = NS(hostapi=0, device=[0, 2])
    sd.query_hostapis = lambda: [{"name": "MME"}]
    sd.query_devices = lambda i=None: devices if i is None else devices[i]
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    assert d.pick_mic("") == 1  # the default is a virtual one
    assert d.pick_mic("usb") == 1
    assert d.list_mics() == ["USB Mic"]


@pytest.mark.parametrize("system", ["win", "mac"])
def test_opens_the_hud_in_its_own_window(monkeypatch, tmp_path, system):
    _on(monkeypatch, system)
    started = []

    class Browser:
        def __init__(self, args, creationflags):
            started.append(args)

        def poll(self):
            return None

    monkeypatch.setattr(d, "EDGE", Path("browser"))
    monkeypatch.setattr(d, "HOME_DIR", tmp_path)
    monkeypatch.setattr(d, "_HUD_PROC", [])
    monkeypatch.setattr(d, "_hud_window", lambda: 0)
    monkeypatch.setattr(d, "_HUD_LAUNCH_LOCK", d.threading.Lock())  # our own
    monkeypatch.setattr(d, "_is_hud", lambda _p: True)
    monkeypatch.setattr(d.subprocess, "Popen", Browser)
    monkeypatch.setattr(d.threading, "Thread", lambda target, **_k: NS(start=target))
    d.open_hud()
    assert started[0][1] == "--app=http://localhost:5173/ultron?app=1"
    assert any("--user-data-dir" in a for a in started[0]) == (system != "win")
    assert len(d._HUD_PROC) == 1


def test_float_is_windows_only(monkeypatch):
    _on(monkeypatch, "mac")
    assert d.float_hud(True) is None


def test_one_copy_only(monkeypatch, tmp_path):
    _on(monkeypatch, "win")
    errors = iter([0, 183])
    kernel = NS(CreateMutexW=lambda *_a: 1, GetLastError=lambda: next(errors))
    monkeypatch.setattr(d.ctypes, "windll", NS(kernel32=kernel), raising=False)
    assert d.already_running() is False and d.already_running() is True

    _on(monkeypatch, "mac")
    monkeypatch.setattr(d, "HOME_DIR", tmp_path)
    held = []
    fcntl = ModuleType("fcntl")
    fcntl.LOCK_EX, fcntl.LOCK_NB = 2, 4

    def flock(f, _how):
        if held:
            raise OSError("locked")
        held.append(f)

    fcntl.flock = flock
    monkeypatch.setitem(sys.modules, "fcntl", fcntl)
    monkeypatch.setattr(d, "_LOCK", [])
    assert d.already_running() is False and d.already_running() is True
    d._LOCK[0].close()


def test_a_second_copy_just_opens_the_window(monkeypatch, tmp_path):
    monkeypatch.setattr(d, "HOME_DIR", tmp_path)
    monkeypatch.setattr(d.sys, "argv", ["x", "--child", "--open"])
    monkeypatch.setattr(d, "already_running", lambda: True)
    opened = []
    monkeypatch.setattr(d, "open_hud", lambda: opened.append(1))
    monkeypatch.setattr(d.time, "sleep", lambda _s: None)
    monkeypatch.setattr(d.logging, "basicConfig", lambda **_k: None)
    d.main()
    assert opened == [1]


@pytest.mark.parametrize("system", ["win", "mac"])
def test_tray_follows_the_state_and_quits(monkeypatch, system):
    _on(monkeypatch, system)
    for name in ("Mouth", "Brain", "Ears"):
        monkeypatch.setattr(d, name, lambda *_a: NS(stop=lambda: None))
    monkeypatch.setattr(d, "load_settings", lambda: dict(d._DEFAULTS))
    monkeypatch.setattr(d, "report_state", lambda _s: None)
    monkeypatch.setattr(d, "stop_services", lambda: None)
    app = d.UltronApp()
    stopped = []
    app.icon = NS(icon=None, title=None, stop=lambda: stopped.append(1))
    app._image = lambda rgb: rgb
    app.set_state("hearing")
    assert (app.icon.title == app.TIPS["hearing"]) == (system == "win")
    app.quit(app.icon, None)
    assert app.done and stopped == ([1] if system == "win" else [])


@pytest.mark.parametrize("system", ["win", "mac"])
def test_run_starts_the_tray_and_the_orb_in_the_right_order(monkeypatch, system):
    _on(monkeypatch, system)
    order = []

    class Icon:
        visible = False

        def __init__(self, *_a):
            order.append("tray")

        def run_detached(self, setup=None):
            order.append("tray runs")

    class Widget:
        def __init__(self, _app):
            order.append("orb")

        def run(self):
            order.append("orb runs")

    monkeypatch.setitem(sys.modules, "pystray", NS(Icon=Icon))
    monkeypatch.setattr(d, "Widget", Widget)
    monkeypatch.setattr(d.threading, "Thread", lambda **_k: NS(start=lambda: None))
    app = d.UltronApp.__new__(d.UltronApp)
    app.COLORS, app._image, app.menu = d.UltronApp.COLORS, lambda c: c, lambda: None
    app.done = False
    app.run()
    first = ["orb", "tray"] if system == "mac" else ["tray"]  # macOS: Tk first
    assert order == [
        *first,
        "tray runs",
        *(["orb"] if system == "win" else []),
        "orb runs",
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows draws it with Tk alone")
def test_orb_and_pilot_pill_draw_with_tk(monkeypatch):
    # ponytail: one Tk window per run; a second is flaky here (can't read Tk's files)
    _on(monkeypatch, "win")
    monkeypatch.setattr(d, "save_settings", lambda _s: None)
    app = NS(
        s={**d._DEFAULTS, "widget": True, "widget_pos": [40, 40]},
        state="idle",
        pilot="",
        pilot_info={"step": 1, "since": 0.0, "took": 0.0},
        done=False,
        toggle_widget=lambda: None,
    )
    w = d.Widget(app)
    w.root.after(2500, lambda: setattr(app, "pilot", "clicking 7"))
    w.root.after(4000, lambda: setattr(app, "done", True))
    w.run()
    assert w.frames["idle"]
    assert w.pill_shown and w.pill_img is not None


@pytest.mark.skipif(sys.platform != "win32", reason="COM is Windows'")
def test_the_voice_thread_starts_com_on_windows(monkeypatch):
    class Stop(Exception):
        pass

    mouth = d.Mouth.__new__(d.Mouth)
    mouth.ready = NS(get=lambda: (_ for _ in ()).throw(Stop))
    with pytest.raises(Stop):
        mouth._loop()


def test_skips_the_macs_loopback_microphones(monkeypatch):
    """Zoom, Loom, Steam and BlackHole each add a "microphone" that hears no one."""
    _on(monkeypatch, "mac")
    names = [
        "ZoomAudioDevice",
        "LoomAudioDevice",
        "Steam Streaming Microphone",
        "BlackHole 2ch",
        "MacBook Pro Microphone",
    ]
    devices = [{"name": n, "max_input_channels": 2, "hostapi": 0} for n in names]
    sd = ModuleType("sounddevice")
    sd.default = NS(hostapi=0, device=[0, 1])  # a call app made itself the default
    sd.query_hostapis = lambda: [{"name": "Core Audio"}]
    sd.query_devices = lambda i=None: devices if i is None else devices[i]
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    assert d.pick_mic("") == 4
    assert d.list_mics() == ["MacBook Pro Microphone"]
