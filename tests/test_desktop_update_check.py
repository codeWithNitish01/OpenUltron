"""Tell the user a newer release exists, and let them start the upgrade themselves.

#181 asks for a user-confirmed update flow: the app reports, it does not install.
Anything else would restart an assistant that holds OS access in the middle of a
task, so the tray says which version is out and names the command.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.setattr(ultron_desktop, "HOME_DIR", tmp_path)
    made = ultron_desktop.UltronApp.__new__(ultron_desktop.UltronApp)
    made.update = {}
    made.said = []
    made.notify = made.said.append
    return made


def _state(monkeypatch, **state):
    from ultron.cli import _version_check

    monkeypatch.setattr(_version_check, "update_state", lambda: dict(state))
    return state


def test_a_newer_release_is_named_with_its_command(app, monkeypatch):
    _state(
        monkeypatch,
        current="1.1.0",
        latest="1.2.0",
        available=True,
        command="ultron self-update",
    )

    app._ask_update(speak=True)

    assert app.update["latest"] == "1.2.0"
    assert app.said == ["Ultron 1.2.0 is out. Run ultron self-update in a terminal."]


def test_being_current_says_so(app, monkeypatch):
    _state(monkeypatch, current="1.2.0", latest="1.2.0", available=False, command="")

    app._ask_update(speak=True)

    assert app.said == ["Ultron is up to date."]


def test_the_boot_check_stays_quiet(app, monkeypatch):
    """A start-up check must not raise a notification on a current install."""
    _state(monkeypatch, current="1.2.0", latest="1.2.0", available=False, command="")

    app._ask_update()

    assert app.update["current"] == "1.2.0"
    assert app.said == []


def test_a_broken_check_says_nothing(app, monkeypatch):
    from ultron.cli import _version_check

    def boom():
        raise RuntimeError("no network")

    monkeypatch.setattr(_version_check, "update_state", boom)

    app._ask_update(speak=True)

    assert app.update == {} and app.said == []


def test_nothing_is_installed_behind_the_users_back(app, monkeypatch):
    """The check only reads. Installing is `ultron self-update`, run by a person."""
    from ultron.cli import _version_check

    called = []
    monkeypatch.setattr(
        _version_check, "update_state", lambda: {"available": True, "latest": "9.9.9"}
    )
    monkeypatch.setattr(
        ultron_desktop.subprocess, "run", lambda *a, **k: called.append(a)
    )

    app._ask_update(speak=True)

    assert called == []


class _FakeMenu:
    """pystray's Menu/MenuItem, recorded instead of drawn.

    ``ultron-desktop`` is an extra: pystray is absent from CI's environment, and
    the menu is exactly what this row adds.
    """

    SEPARATOR = object()

    def __init__(self, *items):
        self.items = [i for i in items if i is not self.SEPARATOR]


class _FakeItem:
    def __init__(self, text, action=None, **kw):
        self.text = text
        self.action = action
        self.kw = kw

    def shown(self):
        visible = self.kw.get("visible")
        return True if visible is None else visible(self)


@pytest.fixture
def tray(monkeypatch):
    pystray = SimpleNamespace(Menu=_FakeMenu, MenuItem=_FakeItem)
    monkeypatch.setitem(sys.modules, "pystray", pystray)
    monkeypatch.setattr(ultron_desktop, "list_mics", lambda: [])
    return pystray


def _item(app, text):
    return next(i for i in app.menu().items if i.text == text)


def test_the_menu_offers_a_check_and_hides_the_badge_until_one_is_found(
    app, tray, monkeypatch
):
    _state(monkeypatch, current="1.1.0", latest=None, available=False, command="")
    app.s = {"listening": True, "private_voice": False, "widget": True, "mic": ""}

    assert _item(app, "Check for updates").shown()
    assert not _item(app, "Ultron update available").shown()


def test_an_available_release_says_which_one(app, tray, monkeypatch):
    _state(
        monkeypatch,
        current="1.1.0",
        latest="1.2.0",
        available=True,
        command="ultron self-update",
    )
    app.s = {"listening": True, "private_voice": False, "widget": True, "mic": ""}
    app._ask_update()

    badge = _item(app, "Ultron update available")
    assert badge.shown()
    badge.action()
    assert app.said == ["Ultron 1.2.0 is out. Run ultron self-update in a terminal."]
