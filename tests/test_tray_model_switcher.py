"""Tray quick model switcher: the Model submenu and its API helpers."""

from unittest import mock

import pytest

pytest.importorskip("pystray")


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
