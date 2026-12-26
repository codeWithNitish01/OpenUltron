"""The HUD's Update button, and the app that has to do the installing."""

from __future__ import annotations

import sys
import types

import pytest

fastapi = pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")

from ultron import owner_lock  # noqa: E402
from ultron.server import ultron_brain  # noqa: E402


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    return TestClient(app, base_url="http://127.0.0.1")


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    monkeypatch.setattr(ultron_brain, "_APP_SEEN", {"at": 0.0})
    monkeypatch.setattr(ultron_brain, "_UPDATE", {"at": 0.0})
    monkeypatch.setattr(owner_lock, "allowed", lambda name: True)


def test_update_asks_only_while_the_app_is_polling():
    """Nothing installs an update but the app, so a request without it must fail."""
    client = _client()
    answer = client.post("/v1/ultron/update").json()
    assert answer["ok"] is False
    assert "app isn't running" in answer["say"]
    assert ultron_brain._UPDATE["at"] == 0.0  # nothing was asked for

    ultron_brain._APP_SEEN["at"] = ultron_brain.time.time()
    answer = client.post("/v1/ultron/update").json()
    assert answer["ok"] is True
    assert ultron_brain._UPDATE["at"] > 0.0


def test_a_stale_poll_is_not_a_running_app(monkeypatch):
    client = _client()
    now = ultron_brain.time.time()
    monkeypatch.setattr(
        ultron_brain, "time", _clock(now - ultron_brain._APP_STALE_S - 1)
    )
    assert client.post("/v1/ultron/update").json()["ok"] is False


def _clock(now: float):
    from types import SimpleNamespace

    return SimpleNamespace(time=lambda: now, monotonic=now)


def test_the_owner_lock_keeps_a_stranger_from_updating(monkeypatch):
    ultron_brain._APP_SEEN["at"] = ultron_brain.time.time()
    monkeypatch.setattr(owner_lock, "allowed", lambda name: False)
    answer = _client().post("/v1/ultron/update").json()
    assert answer["ok"] is False
    assert "Owner lock" in answer["say"]
    assert ultron_brain._UPDATE["at"] == 0.0


def test_events_carry_the_update_request_to_the_app():
    ultron_brain._UPDATE["at"] = 123.0
    body = _client().get("/v1/ultron/events", params={"client": "desktop"}).json()
    assert body["update_at"] == 123.0


def test_the_desktop_poll_is_what_marks_the_app_alive():
    client = _client()
    assert client.get("/v1/ultron/events", params={"client": "hud"}).status_code == 200
    assert ultron_brain._APP_SEEN["at"] == 0.0  # a HUD tab is not the app

    assert client.get("/v1/ultron/events", params={"client": "desktop"}).is_success
    assert ultron_brain._APP_SEEN["at"] > 0.0


def test_the_app_installs_the_update_in_the_environment_it_runs_in(monkeypatch):
    started = []

    class _Proc:
        def wait(self):
            return 0

    def _popen(cmd, **kwargs):
        started.append((cmd, kwargs))
        return _Proc()

    monkeypatch.setattr(ultron_desktop.subprocess, "Popen", _popen)
    monkeypatch.setattr(ultron_desktop, "_UPDATE", [])
    monkeypatch.setattr(ultron_desktop, "UPDATE_LOG", ultron_desktop.HOME_DIR / "x.log")
    code = []
    said = ultron_desktop.update(code.append)

    cmd, kwargs = started[0]
    assert cmd[0] == ultron_desktop.sys.executable
    assert cmd[1:] == ["-m", "ultron.cli", "self-update", "--yes"]
    assert kwargs["cwd"] == ultron_desktop.ROOT
    # A hidden child, or a console window flashes over whatever the user is doing.
    assert kwargs["creationflags"] == ultron_desktop.NOWIN
    assert "Installing the new version" in said
    assert code == [0]  # the worker reports the exit code to whoever asked


def test_an_update_that_fails_is_reported_by_exit_code(monkeypatch):
    class _Proc:
        def wait(self):
            return 3

    monkeypatch.setattr(ultron_desktop.subprocess, "Popen", lambda *a, **k: _Proc())
    monkeypatch.setattr(ultron_desktop, "_UPDATE", [])
    monkeypatch.setattr(ultron_desktop, "UPDATE_LOG", ultron_desktop.HOME_DIR / "x.log")
    code = []
    ultron_desktop.update(code.append)
    assert code == [3]


def test_a_second_update_is_refused_while_the_first_runs(monkeypatch):
    class _Proc:
        def poll(self):
            return None  # still running

        def wait(self):
            return 0

    monkeypatch.setattr(ultron_desktop, "_UPDATE", [_Proc()])
    monkeypatch.setattr(
        ultron_desktop.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned")
    )
    assert "already installing" in ultron_desktop.update()


def test_an_updater_that_cannot_start_says_so(monkeypatch):
    def _popen(*_a, **_k):
        raise OSError("no interpreter")

    monkeypatch.setattr(ultron_desktop, "_UPDATE", [])
    monkeypatch.setattr(ultron_desktop.subprocess, "Popen", _popen)
    monkeypatch.setattr(ultron_desktop, "UPDATE_LOG", ultron_desktop.HOME_DIR / "x.log")
    assert "could not start the update" in ultron_desktop.update()


class _MenuItem:
    """pystray's MenuItem, as far as the menu builder uses it: a label and an action."""

    def __init__(self, text, action=None, **_kwargs):
        self.text = text
        self.action = action


class _Menu:
    SEPARATOR = _MenuItem("- - - -")

    def __init__(self, *items):
        self.items = list(items)


def test_the_tray_menu_has_the_update_item(monkeypatch):
    """pystray is not installed on every runner, and the menu is a pure function of
    it, so the module is stubbed rather than the menu skipped: a skip here would let
    the item disappear unnoticed."""
    monkeypatch.setitem(
        sys.modules,
        "pystray",
        types.SimpleNamespace(Menu=_Menu, MenuItem=_MenuItem),
    )
    monkeypatch.setattr(ultron_desktop, "list_mics", lambda: [])
    app = object.__new__(ultron_desktop.UltronApp)
    app.s = dict(ultron_desktop._DEFAULTS)
    labels = [i.text for i in app.menu().items if isinstance(i, _MenuItem)]
    assert "Update Ultron" in labels
    assert labels.index("Update Ultron") < labels.index("Quit Ultron")


class _Answer:
    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


class _Polled(Exception):
    """Ends the event loop under test: it otherwise runs until the app quits."""


def _poll(monkeypatch, bodies, started=0.0):
    """Run the app's event poll over `bodies` and return what it acted on."""
    app = object.__new__(ultron_desktop.UltronApp)
    app.started = started
    app.icon = None
    app.hud_listening = False
    app.pilot = ""
    app.pilot_info = {}
    app.mouth = type("Mouth", (), {"say": lambda self, text: None})()
    calls = []
    polls = {"n": 0}

    def _get(*_a, **_k):
        if polls["n"] == len(bodies):
            raise _Polled
        polls["n"] += 1
        return _Answer(bodies[polls["n"] - 1])

    def _sleep(_s):
        if polls["n"] == len(bodies):
            raise _Polled

    class _Client:
        get = staticmethod(_get)

    monkeypatch.setattr(ultron_desktop.httpx, "Client", _Client)
    monkeypatch.setattr(ultron_desktop, "float_hud", lambda *a: None)
    monkeypatch.setattr(ultron_desktop.time, "sleep", _sleep)
    app._update = lambda: calls.append("update")
    app._restart = lambda: calls.append("restart")
    with pytest.raises(_Polled):
        app._events()
    return calls


def test_the_app_updates_when_the_hud_asks_once(monkeypatch):
    """Two polls that both carry the same request still install it once."""
    calls = _poll(monkeypatch, [{"update_at": 5.0}, {"update_at": 5.0}])
    assert calls == ["update"]


def test_a_request_from_before_the_app_started_is_ignored(monkeypatch):
    """A request that was already waiting when the app started is not ours to run."""
    assert _poll(monkeypatch, [{"update_at": 5.0}], started=10.0) == []


def test_a_failed_update_keeps_the_app_running(monkeypatch):
    app = object.__new__(ultron_desktop.UltronApp)
    said = []
    app.notify = said.append
    app._restart = lambda: pytest.fail("restarted onto an update that failed")
    app._updated(1)
    assert said and "failed" in said[0]
    assert ultron_desktop.UPDATE_LOG.name in said[0]


def test_a_finished_update_restarts_onto_the_new_files(monkeypatch):
    app = object.__new__(ultron_desktop.UltronApp)
    app.notify = lambda text: pytest.fail("a good update needs no notification")
    restarted = []
    app._restart = lambda: restarted.append(True)
    app._updated(0)
    assert restarted == [True]
