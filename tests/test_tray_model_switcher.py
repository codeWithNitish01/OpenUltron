"""Tray quick model switcher: the Model submenu and its API helpers."""

import sys
import types
from unittest import mock

import pytest


class _MenuItem:
    """pystray's MenuItem, as far as the menus here use it: a label, an action, the
    three attributes a menu reads when it opens, and a submenu in place of an action."""

    def __init__(
        self, text, action=None, checked=None, enabled=True, radio=False, **_kwargs
    ):
        self.text = text
        self.radio = radio
        self._checked = checked
        self._enabled = enabled
        # A menu passed where an action goes is a submenu. A menu is not callable
        # and an action always is, so this needs no reference to the type above it.
        self.submenu = action if action is not None and not callable(action) else None
        self.action = None if self.submenu is not None else action

    def __call__(self, icon=None):
        return self.action(icon, self)

    @property
    def checked(self):
        return (
            bool(self._checked(self))
            if callable(self._checked)
            else bool(self._checked)
        )

    @property
    def enabled(self):
        return (
            bool(self._enabled(self))
            if callable(self._enabled)
            else bool(self._enabled)
        )


class _Menu:
    """pystray builds a menu from its items, or from one callable it calls on every
    open — which is how the Model submenu follows the running server."""

    SEPARATOR = _MenuItem("- - - -")

    def __init__(self, *items):
        self._given = items

    @property
    def items(self):
        if len(self._given) == 1 and not isinstance(self._given[0], _MenuItem):
            return list(self._given[0]())
        return list(self._given)


@pytest.fixture(autouse=True)
def tray(monkeypatch):
    """pystray is an optional extra (the ``ultron-desktop`` group) that the CI test
    job does not install, and these menus are a pure function of it. It is stubbed
    rather than skipped: a skip hid every test in this file on CI, and would have
    let the Model item disappear unnoticed."""
    monkeypatch.setitem(
        sys.modules, "pystray", types.SimpleNamespace(Menu=_Menu, MenuItem=_MenuItem)
    )


def test_tray_brain_state_returns_json_or_empty():
    from ultron.ultron_desktop import tray_brain_state

    with mock.patch("ultron.ultron_desktop.httpx.get") as get:
        get.return_value.is_success = True
        get.return_value.json.return_value = {"mode": "cloud-first"}
        assert tray_brain_state() == {"mode": "cloud-first"}
        get.side_effect = Exception("down")
        assert tray_brain_state() == {}


def test_tray_models_returns_local_list_or_empty():
    from ultron.ultron_desktop import tray_models

    with mock.patch("ultron.ultron_desktop.httpx.get") as get:
        get.return_value.is_success = True
        get.return_value.json.return_value = {"local": ["qwen3:4b", "gemma3:4b"]}
        assert tray_models() == ["qwen3:4b", "gemma3:4b"]
        get.return_value.json.return_value = {"local": []}
        assert tray_models() == []
        get.side_effect = Exception("down")
        assert tray_models() == []


def test_set_brain_mode_posts_mode():
    from ultron.ultron_desktop import set_brain_mode

    with mock.patch("ultron.ultron_desktop.httpx.post") as post:
        post.return_value.is_success = True
        assert set_brain_mode("local-only") is True
        assert post.call_args.kwargs["json"] == {"mode": "local-only"}
        post.return_value.is_success = False
        assert set_brain_mode("cloud-first") is False
        post.side_effect = Exception("down")
        assert set_brain_mode("cloud-first") is False


def test_set_local_model_posts_model():
    from ultron.ultron_desktop import set_local_model

    with mock.patch("ultron.ultron_desktop.httpx.post") as post:
        post.return_value.is_success = True
        assert set_local_model("qwen3:4b") is True
        assert post.call_args.kwargs["json"] == {"local_model": "qwen3:4b"}
        post.return_value.is_success = False
        assert set_local_model("gemma3:4b") is False
        post.side_effect = Exception("down")
        assert set_local_model("gemma3:4b") is False


def test_model_menu_lists_modes_and_installed_models():
    from ultron import ultron_desktop as d

    with (
        mock.patch.object(
            d,
            "tray_brain_state",
            return_value={"mode": "local-only", "local_model": "qwen3:4b"},
        ),
        mock.patch.object(d, "tray_models", return_value=["qwen3:4b", "gemma3:4b"]),
    ):
        menu = d._build_model_menu()
        items = list(menu.items)
        texts = [i.text for i in items]
        assert "Cloud first (local fallback)" in texts
        assert "Local only (private)" in texts
        assert "qwen3:4b" in texts
        assert "gemma3:4b" in texts
        mode_item = next(i for i in items if i.text == "Local only (private)")
        model_item = next(i for i in items if i.text == "qwen3:4b")
        assert mode_item.checked is True
        assert model_item.checked is True


def test_model_menu_without_installed_models_shows_disabled_note():
    from ultron import ultron_desktop as d

    with (
        mock.patch.object(d, "tray_brain_state", return_value={}),
        mock.patch.object(d, "tray_models", return_value=[]),
    ):
        items = list(d._build_model_menu().items)
        note = next(i for i in items if "No local models" in i.text)
        assert note.enabled is False


def test_model_menu_actions_call_setters():
    from ultron import ultron_desktop as d

    with (
        mock.patch.object(d, "tray_brain_state", return_value={}),
        mock.patch.object(d, "tray_models", return_value=["qwen3:4b"]),
        mock.patch.object(d, "set_brain_mode") as set_mode,
        mock.patch.object(d, "set_local_model") as set_model,
    ):
        items = list(d._build_model_menu().items)
        next(i for i in items if i.text == "Local only (private)")(None)
        next(i for i in items if i.text == "qwen3:4b")(None)
        set_mode.assert_called_once_with("local-only")
        set_model.assert_called_once_with("qwen3:4b")


def test_app_menu_includes_model_submenu():
    from ultron import ultron_desktop as d

    app = d.UltronApp.__new__(d.UltronApp)
    app.s = dict(d._DEFAULTS)
    app.pilot = ""
    with (
        mock.patch.object(d, "list_mics", return_value=["Mic 1"]),
        mock.patch.object(d, "autostart_on", return_value=False),
        mock.patch.object(d, "tray_brain_state", return_value={}),
        mock.patch.object(d, "tray_models", return_value=["qwen3:4b"]),
    ):
        items = list(app.menu().items)
        model_item = next(i for i in items if i.text == "Model")
        assert model_item.submenu is not None
        sub_texts = [i.text for i in model_item.submenu.items]
    assert "qwen3:4b" in sub_texts
