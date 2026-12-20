"""The desktop app starts even when a service can't: it says why instead of hanging."""

from __future__ import annotations

import logging
import types

import pytest

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")


class FakeProc:
    def __init__(self, cmd, exit_code=None):
        self.cmd, self.pid, self.returncode = cmd, 1, exit_code

    def poll(self):
        return self.returncode


@pytest.fixture
def services(monkeypatch, tmp_path):
    """Fake ports and processes: a started server's port opens unless told not to."""
    state = {"spawned": [], "server_exit": None, "server_opens": True, "omni_up": False}

    def popen(cmd, **kw):
        if state.get("fail") and state["fail"] in " ".join(cmd):
            raise FileNotFoundError(2, "The system cannot find the file specified")
        is_server = "serve" in cmd
        proc = FakeProc(cmd, state["server_exit"] if is_server else None)
        state["spawned"].append(cmd)
        return proc

    def port_open(port):
        if port == 20128:  # OmniRoute: up once launched, or already running
            return state["omni_up"] or any("--no-open" in c for c in state["spawned"])
        server_started = any("serve" in c for c in state["spawned"])
        return port == 8000 and server_started and state["server_opens"]

    monkeypatch.setattr(ultron_desktop, "HOME_DIR", tmp_path)
    monkeypatch.setattr(ultron_desktop.subprocess, "Popen", popen)
    monkeypatch.setattr(ultron_desktop, "_port_open", port_open)
    monkeypatch.setattr(ultron_desktop, "_is_hud", lambda port: False)
    monkeypatch.setattr(ultron_desktop, "_pick_port", lambda first, ours, env: first)
    monkeypatch.setattr(ultron_desktop.time, "sleep", lambda s: None)
    monkeypatch.setattr(ultron_desktop, "_uses_local_omniroute", lambda: True)
    monkeypatch.setattr(ultron_desktop, "_CHILDREN", [])
    return state


def _spawned(state, word):
    return [c for c in state["spawned"] if any(word in part for part in c)]


def test_missing_omniroute_is_a_warning_not_a_crash(services, monkeypatch, caplog):
    monkeypatch.setattr(ultron_desktop, "_omniroute_cmd", lambda: None)
    with caplog.at_level(logging.WARNING, logger="ultron.desktop"):
        problems = ultron_desktop.ensure_services()
    assert problems == ["No cloud brain set up: answering from the local model"]
    assert "OmniRoute isn't installed" in caplog.text
    assert not _spawned(services, "omniroute")
    assert _spawned(services, "serve") and _spawned(services, "gui")


def test_installed_omniroute_is_started(services, monkeypatch):
    monkeypatch.setattr(ultron_desktop, "_omniroute_cmd", lambda: "omniroute.cmd")
    assert ultron_desktop.ensure_services() == []
    assert services["spawned"][0] == ["omniroute.cmd", "--no-open"]


def test_running_omniroute_is_not_started_again(services, monkeypatch):
    monkeypatch.setattr(ultron_desktop, "_omniroute_cmd", lambda: "omniroute.cmd")
    services["omni_up"] = True
    assert ultron_desktop.ensure_services() == []
    assert not _spawned(services, "omniroute")


def test_omniroute_that_wont_launch_is_skipped(services, monkeypatch):
    monkeypatch.setattr(ultron_desktop, "_omniroute_cmd", lambda: "omniroute.cmd")
    services["fail"] = "omniroute"
    problems = ultron_desktop.ensure_services()
    assert problems == ["OmniRoute didn't start: answering from the local model"]
    assert _spawned(services, "serve")  # the rest still starts


def test_server_that_wont_launch_is_reported(services, monkeypatch, caplog):
    monkeypatch.setattr(ultron_desktop, "_uses_local_omniroute", lambda: False)
    services["fail"] = "ultron.cli serve"
    with caplog.at_level(logging.ERROR, logger="ultron.desktop"):
        problems = ultron_desktop.ensure_services()
    assert problems == ["The Ultron server didn't start"]
    assert "Could not start the Ultron server" in caplog.text


def test_server_that_exits_is_reported_at_once(services, monkeypatch):
    monkeypatch.setattr(ultron_desktop, "_uses_local_omniroute", lambda: False)
    services.update(server_exit=1, server_opens=False)
    problems = ultron_desktop.ensure_services()
    assert problems == ["The Ultron server stopped while starting"]


def test_every_state_has_a_colour_tip_and_orb_look():
    app = ultron_desktop.UltronApp
    assert set(app.COLORS) == set(app.TIPS) == set(ultron_desktop.Widget.ALPHA)


def test_services_know_their_tray(services, monkeypatch):
    """Each service gets the tray's pid, so it ends with the tray (parent_watch)."""
    envs = []
    popen = ultron_desktop.subprocess.Popen

    def spy(cmd, **kw):
        envs.append(kw.get("env") or {})
        return popen(cmd, **kw)

    monkeypatch.setattr(ultron_desktop.subprocess, "Popen", spy)
    monkeypatch.setattr(ultron_desktop, "_uses_local_omniroute", lambda: False)
    ultron_desktop.ensure_services()
    assert envs and all(
        e.get("ULTRON_PARENT_PID") == str(ultron_desktop.os.getpid()) for e in envs
    )


# -- the tray keeps its server running ------------------------------------------------


class FakeApp:
    def __init__(self):
        self.states, self.notes = [], []

    def set_state(self, state):
        self.states.append(state)

    def notify(self, text):
        self.notes.append(text)


@pytest.fixture
def server_monitor(services, monkeypatch):
    """A ServerMonitor over a fake server: health and restarts are scripted."""
    monkeypatch.setattr(ultron_desktop, "_uses_local_omniroute", lambda: False)
    ultron_desktop.ensure_services()
    state = {"healthy": True, "ended": [], "stopped": 0, "comes_back": True}
    monitor = ultron_desktop.ServerMonitor(FakeApp())
    monkeypatch.setattr(monitor, "healthy", lambda: state["healthy"])
    monkeypatch.setattr(ultron_desktop, "_end_server", state["ended"].append)
    monkeypatch.setattr(
        ultron_desktop,
        "stop_server",
        lambda: state.update(stopped=state["stopped"] + 1),
    )
    monkeypatch.setattr(monitor, "_answers", lambda proc, port: state["comes_back"])
    return monitor, state


def _servers(services):
    return sum("serve" in cmd for cmd in services["spawned"])


def test_a_healthy_server_is_left_alone(server_monitor, services):
    monitor, _ = server_monitor
    for _ in range(10):
        monitor.check()
    assert _servers(services) == 1 and not monitor.app.notes


def test_a_deaf_server_is_restarted_after_about_30_s(server_monitor, services):
    monitor, state = server_monitor
    old = ultron_desktop._SERVER["proc"]
    state["healthy"] = False
    for _ in range(monitor.FAILS - 1):
        monitor.check()
    assert _servers(services) == 1  # not yet: a slow moment isn't a dead server
    monitor.check()
    assert _servers(services) == 2
    assert state["ended"] == [old]  # the deaf one is ended, alive or not
    assert monitor.app.states[-1] == "idle"
    assert "restarting" in monitor.app.notes[0] and "back" in monitor.app.notes[-1]


def test_a_server_that_exits_is_restarted_at_once(server_monitor, services):
    monitor, _ = server_monitor
    ultron_desktop._SERVER["proc"].returncode = 1
    monitor.check()
    assert _servers(services) == 2


def test_gives_up_after_two_failed_restarts_until_asked(
    server_monitor, services, monkeypatch
):
    monitor, state = server_monitor
    state.update(healthy=False, comes_back=False)
    services["server_exit"] = 1  # every restarted server exits too
    ultron_desktop._SERVER["proc"].returncode = 1
    monitor.check()
    assert not monitor.gave_up and monitor.app.states[-1] == "starting"
    monitor.check()
    assert monitor.gave_up and monitor.app.states[-1] == "failed"
    monitor.check()
    assert _servers(services) == 3  # no more tries on its own
    started = []
    monkeypatch.setattr(
        ultron_desktop.threading,
        "Thread",
        lambda target, args, **kw: types.SimpleNamespace(
            start=lambda: started.append(target(*args))
        ),
    )
    state["comes_back"] = True
    monitor.restart_now()  # the tray's "Restart server"
    assert (
        started == [True] and not monitor.gave_up and monitor.app.states[-1] == "idle"
    )


def test_someone_elses_server_is_only_reported(server_monitor, services):
    monitor, state = server_monitor
    ultron_desktop._SERVER["proc"] = None
    state["healthy"] = False
    for _ in range(monitor.FAILS * 2):
        monitor.check()
    assert _servers(services) == 1 and not state["ended"] and not state["stopped"]
    assert len(monitor.app.notes) == 1  # said once


# -- no watchdog: restart starts a fresh copy, a crash stays stopped -----------------


def test_there_is_no_watchdog():
    assert not hasattr(ultron_desktop, "watchdog")


def test_restart_starts_a_copy_that_waits_for_this_one(monkeypatch):
    started = []
    monkeypatch.setattr(
        ultron_desktop.subprocess, "Popen", lambda cmd, **kw: started.append(cmd)
    )
    monkeypatch.setattr(ultron_desktop.sys, "argv", ["x", "--after", "7", "--open"])
    ultron_desktop.start_successor()
    (cmd,) = started
    assert cmd[-2:] == ["--after", str(ultron_desktop.os.getpid())]
    assert "--open" not in cmd and "7" not in cmd


def test_running_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_desktop, "RUNNING", tmp_path / "desktop.running")
    ultron_desktop.mark_running()
    data = ultron_desktop.json.loads(ultron_desktop.RUNNING.read_text("utf-8"))
    assert data["pid"] == ultron_desktop.os.getpid()
    ultron_desktop.clear_running()
    assert not ultron_desktop.RUNNING.exists()


def test_new_copy_waits_for_the_old_one(monkeypatch):
    waited = []
    monkeypatch.setattr(ultron_desktop, "wait_for", waited.append)
    monkeypatch.setattr(ultron_desktop.sys, "argv", ["x", "--after", "1234"])
    monkeypatch.setattr(ultron_desktop, "HOME_DIR", ultron_desktop.HOME_DIR)
    monkeypatch.setattr(ultron_desktop.logging, "basicConfig", lambda **kw: None)
    # Stop right after the wait: the mutex check says another copy is running.
    monkeypatch.setattr(
        ultron_desktop.ctypes,
        "windll",
        types.SimpleNamespace(
            kernel32=types.SimpleNamespace(
                CreateMutexW=lambda *a: 1, GetLastError=lambda: 183
            )
        ),
        raising=False,
    )
    ultron_desktop.main()
    assert waited == [1234]


def test_waiting_for_a_finished_copy_returns_at_once():
    ultron_desktop.wait_for(999999999, timeout=1)  # no such process: no error, no wait
