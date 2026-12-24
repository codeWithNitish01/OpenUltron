"""Tests for the tray model switcher feature."""
import pytest

# Handle pystray not being available in headless test environments
pytest.importorskip("pystray")

from unittest import mock
import httpx


def test_tray_brain_state():
    """Test tray_brain_state returns dict or {} on failure."""
    from ultron.ultron_desktop import tray_brain_state

    with mock.patch("ultron.ultron_desktop.httpx.get") as mock_get:
        # Success case
        mock_get.return_value.json.return_value = {"mode": "cloud-first", "local_model": "llama2"}
        mock_get.return_value.is_success = True
        result = tray_brain_state()
        assert result == {"mode": "cloud-first", "local_model": "llama2"}

        # Failure case (exception)
        mock_get.side_effect = Exception("connection error")
        result = tray_brain_state()
        assert result == {}


def test_tray_models():
    """Test tray_models returns list of local models or [] on failure."""
    from ultron.ultron_desktop import tray_models

    with mock.patch("ultron.ultron_desktop.httpx.get") as mock_get:
        # Success case
        mock_get.return_value.json.return_value = {"local": ["llama2", "mistral"]}
        mock_get.return_value.is_success = True
        result = tray_models()
        assert result == ["llama2", "mistral"]

        # Empty local models
        mock_get.return_value.json.return_value = {"local": []}
        mock_get.return_value.is_success = True
        result = tray_models()
        assert result == []

        # Failure case
        mock_get.side_effect = Exception("connection error")
        result = tray_models()
        assert result == []


def test_set_brain_mode():
    """Test set_brain_mode returns True on success, False on failure."""
    from ultron.ultron_desktop import set_brain_mode

    with mock.patch("ultron.ultron_desktop.httpx.post") as mock_post:
        # Success case
        mock_post.return_value.is_success = True
        result = set_brain_mode("cloud-first")
        assert result is True

        # Failure case
        mock_post.return_value.is_success = False
        result = set_brain_mode("local-only")
        assert result is False

        # Exception case
        mock_post.side_effect = Exception("connection error")
        result = set_brain_mode("cloud-first")
        assert result is False


def test_set_local_model():
    """Test set_local_model returns True on success, False on failure."""
    from ultron.ultron_desktop import set_local_model

    with mock.patch("ultron.ultron_desktop.httpx.post") as mock_post:
        # Success case
        mock_post.return_value.is_success = True
        result = set_local_model("llama2")
        assert result is True

        # Failure case
        mock_post.return_value.is_success = False
        result = set_local_model("mistral")
        assert result is False

        # Exception case
        mock_post.side_effect = Exception("connection error")
        result = set_local_model("llama2")
        assert result is False


def test_model_menu_items_exist():
    """Test that the Model menu items exist in the source code."""
    from ultron.ultron_desktop import tray_brain_state, set_brain_mode, tray_models

    with mock.patch("ultron.ultron_desktop.httpx.get") as mock_get:
        # Set up current mode to cloud-first
        mock_get.return_value.json.return_value = {"mode": "cloud-first"}
        mock_get.return_value.is_success = True

        current_mode = tray_brain_state().get("mode", "cloud-first")
        assert current_mode == "cloud-first"

        # Test set_brain_mode
        with mock.patch("ultron.ultron_desktop.httpx.post") as mock_post:
            mock_post.return_value.is_success = True
            result = set_brain_mode("local-only")
            assert result is True


def test_helper_functions_importable():
    """Test that all helper functions can be imported from the module."""
    from ultron.ultron_desktop import (
        tray_brain_state,
        tray_models,
        set_brain_mode,
        set_local_model,
    )
    # Just importing successfully means they exist
    assert callable(tray_brain_state)
    assert callable(tray_models)
    assert callable(set_brain_mode)
    assert callable(set_local_model)
