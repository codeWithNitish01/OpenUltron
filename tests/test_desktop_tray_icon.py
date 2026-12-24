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
    # main's tooltip appends the brain mode, read from the server after start up.
    app.mode = ""
    app.mode_checked = 0.0
    app.icon = None
    app.done = False
    app._image = lambda _rgb: None
    app.menu = lambda: None
    return app


def _widget(app, fake_tk):
    """A Widget with just what _menu() touches; tkinter is not available off Windows."""
    widget = object.__new__(ultron_desktop.Widget)
    widget.app = app
    widget.tk = fake_tk
    widget.win = None
    return widget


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


def test_set_state_without_icon_still_reports(
    fake_pystray, settings, monkeypatch
) -> None:
    """With `tray_icon: false` the orb and the window still have to follow."""
    reported: list[str] = []
    monkeypatch.setattr(ultron_desktop, "report_state", reported.append)
    app = _app(tray_icon=False)
    app._start_tray()
    for state in ("starting", "idle", "hearing", "speaking"):
        app.set_state(state)
    assert app.state == "speaking"
    assert reported == ["starting", "idle", "hearing", "speaking"]
    assert app.icon is None


def test_set_state_colours_the_icon_when_there_is_one(
    fake_pystray, settings, monkeypatch
) -> None:
    monkeypatch.setattr(ultron_desktop, "report_state", lambda _state: None)
    app = _app(tray_icon=True)
    app._start_tray()
    app.set_state("hearing")
    assert app.state == "hearing"
    assert app.icon.title == ultron_desktop.UltronApp.TIPS["hearing"]


def test_set_state_reports_once_per_change(fake_pystray, settings, monkeypatch) -> None:
    reported: list[str] = []
    monkeypatch.setattr(ultron_desktop, "report_state", reported.append)
    app = _app(tray_icon=False)
    app.set_state("idle")
    app.set_state("idle")
    assert reported == ["idle"]


def test_quit_from_the_orb_menu_needs_no_icon(
    fake_pystray, settings, monkeypatch
) -> None:
    """The orb's Quit is the way out with the tray icon off."""
    monkeypatch.setattr(ultron_desktop.UltronApp, "mouth", None, raising=False)
    monkeypatch.setattr(ultron_desktop, "stop_services", lambda: None)
    app = _app(tray_icon=False)
    app.mouth = types.SimpleNamespace(stop=lambda: None)
    app.quit()  # no icon, no arguments: the orb menu calls it this way
    assert app.done is True


def test_hiding_the_widget_needs_a_tray_icon(
    fake_pystray, settings, monkeypatch
) -> None:
    monkeypatch.setattr(ultron_desktop, "save_settings", lambda _s: None)
    app = _app(tray_icon=False, widget=True)
    app.notify = lambda _text: None
    app.toggle_widget()  # refused: the tray cannot bring it back
    assert app.s["widget"] is True


def test_hiding_the_widget_is_allowed_with_a_tray_icon(
    fake_pystray, settings, monkeypatch
) -> None:
    monkeypatch.setattr(ultron_desktop, "save_settings", lambda _s: None)
    app = _app(tray_icon=True, widget=True)
    app._start_tray()
    app.toggle_widget()
    assert app.s["widget"] is False


def test_turning_the_tray_off_needs_the_widget(
    fake_pystray, settings, monkeypatch
) -> None:
    monkeypatch.setattr(ultron_desktop, "save_settings", lambda _s: None)
    app = _app(tray_icon=True, widget=False)
    app.notify = lambda _text: None
    app._start_tray()
    icon = app.icon
    assert app.set_tray_icon(False) is False
    assert app.s["tray_icon"] is True and app.icon is icon and not icon.stopped


def test_turning_the_tray_off_works_with_the_widget_showing(
    fake_pystray, settings, monkeypatch
) -> None:
    monkeypatch.setattr(ultron_desktop, "save_settings", lambda _s: None)
    app = _app(tray_icon=True, widget=True)
    app._start_tray()
    icon = app.icon
    assert app.set_tray_icon(False) is True
    assert app.s["tray_icon"] is False and app.icon is None and icon.stopped


def test_the_orb_menu_offers_the_tray_and_quit(
    fake_pystray, settings, monkeypatch
) -> None:
    """With the tray icon off, the orb is the only place Quit can live."""
    monkeypatch.setattr(ultron_desktop, "save_settings", lambda _s: None)
    monkeypatch.setattr(ultron_desktop, "open_hud", lambda: None)
    monkeypatch.setattr(ultron_desktop, "stop_services", lambda: None)
    app = _app(tray_icon=False, widget=True)
    app.mouth = types.SimpleNamespace(stop=lambda: None)

    class FakeMenu:
        def __init__(self, _master=None, tearoff=0) -> None:
            self.items = []

        def add_command(self, label, command=None, state=None) -> None:
            self.items.append(("command", label, command, state))

        def add_checkbutton(self, label, variable=None, command=None) -> None:
            self.items.append(("check", label, command, "normal"))

        def add_separator(self) -> None:
            self.items.append(("separator", None, None, None))

    fake_tk = types.SimpleNamespace(
        Menu=FakeMenu,
        BooleanVar=lambda value=False: types.SimpleNamespace(get=lambda: value),
    )
    widget = _widget(app, fake_tk)
    menu = widget._menu()
    labels = [item[1] for item in menu.items if item[0] != "separator"]
    assert "Quit Ultron" in labels
    assert "Show tray icon" in labels
    by_label = {item[1]: item for item in menu.items if item[0] != "separator"}
    # Hiding the widget is offered but refused: nothing would bring it back.
    assert by_label["Hide this widget"][3] == "disabled"
    # Both entries act on the app, not on a stale copy of the settings.
    by_label["Quit Ultron"][2]()
    assert app.done is True


def test_the_orb_menu_puts_the_tick_back_when_the_tray_is_refused(
    fake_pystray, settings, monkeypatch
) -> None:
    """The widget is hidden, so the tray has to stay: the box must show it as on."""
    monkeypatch.setattr(ultron_desktop, "save_settings", lambda _s: None)
    monkeypatch.setattr(ultron_desktop, "open_hud", lambda: None)
    app = _app(tray_icon=True, widget=False)
    app.notify = lambda _text: None
    app._start_tray()

    class _Var:
        def __init__(self, value=False) -> None:
            self.value = value
            self.writes: list[bool] = []

        def get(self) -> bool:
            return self.value

        def set(self, value: bool) -> None:
            self.writes.append(value)
            self.value = value

    fake_tk = types.SimpleNamespace(
        Menu=type(
            "M",
            (),
            {
                "__init__": lambda self, *a, **k: None,
                "add_command": lambda self, **k: None,
                "add_checkbutton": lambda self, **k: None,
                "add_separator": lambda self: None,
            },
        ),
        BooleanVar=lambda value=False: _Var(value),
    )
    widget = _widget(app, fake_tk)
    widget._menu()
    widget.tray_var.set(False)  # the user unticks it
    widget._toggle_tray()
    assert widget.tray_var.get() is True
    assert widget.tray_var.writes[-1] is True
    assert app.s["tray_icon"] is True and app.icon is not None


def test_the_orb_menu_enables_hiding_once_the_tray_is_back(
    fake_pystray, settings, monkeypatch
) -> None:
    monkeypatch.setattr(ultron_desktop, "save_settings", lambda _s: None)
    monkeypatch.setattr(ultron_desktop, "open_hud", lambda: None)
    app = _app(tray_icon=False, widget=True)

    class FakeMenu:
        def __init__(self, _master=None, tearoff=0) -> None:
            self.items = []

        def add_command(self, label, command=None, state=None) -> None:
            self.items.append(("command", label, command, state))

        def add_checkbutton(self, label, variable=None, command=None) -> None:
            self.items.append(("check", label, command, "normal"))

        def add_separator(self) -> None:
            self.items.append(("separator", None, None, None))

    fake_tk = types.SimpleNamespace(
        Menu=FakeMenu,
        BooleanVar=lambda value=False: types.SimpleNamespace(get=lambda: value),
    )
    widget = _widget(app, fake_tk)
    app.set_tray_icon(True)
    menu = widget._menu()  # rebuilt, so it sees the new tray icon
    state = {i[1]: i[3] for i in menu.items if i[0] != "separator"}
    assert state["Hide this widget"] == "normal"


def test_run_shows_the_widget_when_launched_with_neither(
    fake_pystray, settings, monkeypatch
) -> None:
    """Tray off and widget hidden leaves no way to click anything, not even Quit."""
    monkeypatch.setattr(ultron_desktop, "save_settings", lambda _s: None)

    class _Widget:
        def __init__(self, _app) -> None:
            pass

        def run(self) -> None:
            pass

    class _Thread:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def start(self) -> None:
            pass

    monkeypatch.setattr(ultron_desktop, "Widget", _Widget)
    monkeypatch.setattr(ultron_desktop.threading, "Thread", _Thread)
    app = _app(tray_icon=False, widget=False)
    app.run()
    assert app.s["widget"] is True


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
