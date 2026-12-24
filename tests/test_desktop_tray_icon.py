"""The `tray_icon` setting in desktop.json, and a tray that never crashes the app."""

from __future__ import annotations

import json
import sys
import types

import pytest

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")


class FakeIcon:
    created: list[FakeIcon] = []

    def __init__(self, name, image, title, menu) -> None:
        self.name = name
        self.image = image
        self.title = title
        self.menu = menu
        self.started = False
        self.stopped = False
        FakeIcon.created.append(self)

    def run_detached(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True


@pytest.fixture
def settings(tmp_path, monkeypatch):
    path = tmp_path / "desktop.json"
    monkeypatch.setattr(ultron_desktop, "SETTINGS", path)
    return path


@pytest.fixture
def fake_pystray(monkeypatch):
    FakeIcon.created = []
    monkeypatch.setitem(sys.modules, "pystray", types.SimpleNamespace(Icon=FakeIcon))


def _app(**settings) -> object:
    app = object.__new__(ultron_desktop.UltronApp)
    app.s = {**ultron_desktop._DEFAULTS, **settings}
    app.state = ""
    app.icon = None
    app.done = False
    app._image = lambda _rgb: None
    app.menu = lambda: None
    return app


def test_load_settings_defaults_tray_icon_on(settings) -> None:
    assert ultron_desktop.load_settings()["tray_icon"] is True


def test_load_settings_respects_tray_icon_false(settings) -> None:
    settings.write_text(json.dumps({"tray_icon": False}), encoding="utf-8")
    assert ultron_desktop.load_settings()["tray_icon"] is False


def test_start_tray_creates_and_starts_the_icon(fake_pystray, settings) -> None:
    app = _app(tray_icon=True)
    app._start_tray()
    assert isinstance(app.icon, FakeIcon)
    assert app.icon.started and app.icon.name == "ultron"
    app._start_tray()  # idempotent: no second icon
    assert len(FakeIcon.created) == 1
    assert app.icon is FakeIcon.created[0]


def test_start_tray_does_nothing_when_disabled(fake_pystray, settings, caplog) -> None:
    app = _app(tray_icon=False)
    app._start_tray()
    assert app.icon is None
    assert not FakeIcon.created
    assert "tray_icon=false" in caplog.text


def test_failing_tray_does_not_raise(
    fake_pystray, settings, monkeypatch, caplog
) -> None:
    def boom(*_args, **_kwargs):
        raise RuntimeError("no tray")

    monkeypatch.setitem(
        sys.modules,
        "pystray",
        types.SimpleNamespace(Icon=type("Broken", (), {"__init__": boom})),
    )
    app = _app(tray_icon=True)
    app._start_tray()  # no error
    assert app.icon is None
    assert "Tray icon failed to start" in caplog.text


def test_toggle_off_stops_and_clears_the_icon(fake_pystray, settings) -> None:
    app = _app(tray_icon=True)
    app._start_tray()
    icon = app.icon
    app._toggle("tray_icon")(None, None)
    assert app.s["tray_icon"] is False
    assert app.icon is None and icon.stopped
    assert json.loads(settings.read_text(encoding="utf-8"))["tray_icon"] is False


def test_toggle_on_restarts_the_icon(fake_pystray, settings) -> None:
    app = _app(tray_icon=False)
    app._start_tray()
    assert app.icon is None
    app._toggle("tray_icon")(None, None)
    assert app.s["tray_icon"] is True
    assert isinstance(app.icon, FakeIcon) and app.icon.started
    assert json.loads(settings.read_text(encoding="utf-8"))["tray_icon"] is True


def test_set_state_without_icon_does_not_raise(fake_pystray, settings) -> None:
    app = _app(tray_icon=False)
    app.set_state("idle")  # guarded: no icon
    assert app.state == ""


def test_run_with_tray_disabled_still_runs_the_widget(
    fake_pystray, settings, monkeypatch
) -> None:
    ran: list[str] = []

    class _Widget:
        def __init__(self, _app) -> None:
            pass

        def run(self) -> None:
            ran.append("widget")

    class _Thread:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def start(self) -> None:
            pass

    monkeypatch.setattr(ultron_desktop, "Widget", _Widget)
    monkeypatch.setattr(ultron_desktop.threading, "Thread", _Thread)
    app = _app(tray_icon=False)
    app.run()
    assert ran == ["widget"]
    assert app.icon is None and not FakeIcon.created
