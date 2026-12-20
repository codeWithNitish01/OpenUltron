"""'What's on my screen': local first; the cloud only with the user's yes, and never
while a password field is showing."""

from __future__ import annotations

import types

import httpx
import pytest
from PIL import Image

from tests.desktop_fakes import fake_desktop_control

assistant_tools = pytest.importorskip("ultron.server.assistant_tools")


@pytest.fixture
def screen(monkeypatch):
    """A fake screen, local model, keys file, password check and cloud model."""
    state = {
        "local": "error",  # "error" or the local model's answer
        "keys": {},
        "password": False,
        "cloud": "A spreadsheet of sales.",
        "looks": [],
    }
    from PIL import ImageGrab

    monkeypatch.setattr(ImageGrab, "grab", lambda: Image.new("RGB", (64, 48)))

    def post(url, **kw):
        if state["local"] == "error":
            raise httpx.ConnectError("Ollama isn't running")
        return httpx.Response(
            200,
            json={"message": {"content": state["local"]}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(assistant_tools.httpx, "post", post)
    monkeypatch.setattr(
        "ultron.server.cloud_router._load_keys", lambda: dict(state["keys"])
    )
    monkeypatch.delenv("ULTRON_SCREEN_CLOUD", raising=False)
    fake_desktop_control(
        monkeypatch, types.SimpleNamespace(password_showing=lambda: state["password"])
    )

    def look(image, question, prompt="", local=True, prefer=""):
        state["looks"].append({"question": question, "prompt": prompt, "local": local})
        return state["cloud"]

    monkeypatch.setattr("ultron.server.vision_mode.look", look)
    return state


def test_local_model_reads_it_and_nothing_leaves(screen):
    screen["local"] = "A code editor."
    screen["keys"] = {"ULTRON_SCREEN_CLOUD": "1"}
    assert assistant_tools.read_screen("what's this?") == "A code editor."
    assert screen["looks"] == []


def test_without_consent_no_picture_goes_out(screen):
    assert (
        assistant_tools.read_screen("what's this?") == assistant_tools.SCREEN_CLOUD_OFF
    )
    assert screen["looks"] == []


def test_with_consent_the_cloud_reads_it(screen):
    screen["keys"] = {"ULTRON_SCREEN_CLOUD": "1", "NVIDIA_API_KEY": "k"}
    assert assistant_tools.read_screen("what's this?") == "A spreadsheet of sales."
    (call,) = screen["looks"]
    assert call["local"] is False  # the local model already failed
    assert "what's this?" in call["prompt"] and "screenshot" in call["prompt"]


def test_an_empty_setting_in_the_file_beats_an_old_yes(screen, monkeypatch):
    """Taking consent back in cloud-keys.env works at once, without a restart."""
    monkeypatch.setenv("ULTRON_SCREEN_CLOUD", "1")  # loaded when Ultron started
    screen["keys"] = {"ULTRON_SCREEN_CLOUD": ""}
    assert (
        assistant_tools.read_screen("what's this?") == assistant_tools.SCREEN_CLOUD_OFF
    )
    assert screen["looks"] == []


def test_never_while_a_password_field_shows(screen):
    screen["keys"] = {"ULTRON_SCREEN_CLOUD": "1"}
    screen["password"] = True
    assert "password field" in assistant_tools.read_screen("what's this?")
    assert screen["looks"] == []


def test_no_password_check_means_no_picture(screen, monkeypatch):
    screen["keys"] = {"ULTRON_SCREEN_CLOUD": "1"}
    fake_desktop_control(monkeypatch, None)  # can't be imported here
    assert "can't check the screen" in assistant_tools.read_screen("what's this?")
    assert screen["looks"] == []


def test_cloud_without_an_answer_says_what_it_needs(screen):
    screen["keys"] = {"ULTRON_SCREEN_CLOUD": "1"}
    screen["cloud"] = ""
    assert "NVIDIA or OpenRouter key" in assistant_tools.read_screen("what's this?")
