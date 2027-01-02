from unittest.mock import MagicMock

import pytest

from ultron.server import assistant_tools
from ultron.server import ultron_brain as brain
from ultron.server import whatsapp_web as wa


@pytest.fixture
def chat(monkeypatch):
    page = MagicMock()
    page.open.return_value = "tab"
    page.select.return_value = ""
    page.stopped.return_value = False
    field = MagicMock()
    field.GetValuePattern.return_value.Value = ""
    page.chat.return_value = (("tab", 1, 2), field)
    page.send.return_value = "Submitted"
    monkeypatch.setattr(wa, "_run", lambda action: action(page))
    monkeypatch.setattr(wa, "_sessions", {})
    monkeypatch.setattr(brain, "_DRAFTS", {})
    monkeypatch.setattr(brain, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda _: False)

    def say(text):
        return "".join(brain.reply_stream("voice", [{"role": "user", "content": text}]))

    return say, page


def test_voice_chat(chat):
    say, page = chat
    assert "Which chat" in say("Open WhatsApp Web")
    assert "Maya" in say("Maya")
    assert "Hello!" in say("send a message Hello!")
    page.send.assert_not_called()
    assert say("Yes, send it.") == "Submitted"
    page.send.assert_called_once()
    assert page.send.call_args.args[0]["contact"] == "Maya"
    assert not brain._DRAFTS


@pytest.mark.parametrize("answer", ["cancel", "yes", "send it later", "expired"])
def test_no_submission(chat, answer):
    say, page = chat
    assert "Maya" in say("Open WhatsApp Web and open chat with Maya and send Hello")
    if answer == "expired":
        brain._DRAFTS["voice"]["ts"] = 0
        answer = "send it"
    say(answer)
    page.send.assert_not_called()
    assert not brain._DRAFTS


def test_changed_chat(chat):
    say, page = chat
    say("Open Maya's chat on WhatsApp")
    page.chat.return_value = None
    assert "changed" in say("send hello")
    assert not brain._DRAFTS


@pytest.mark.parametrize("changed", [False, True])
def test_verified_button_only(monkeypatch, changed):
    monkeypatch.setattr(wa.time, "sleep", lambda _: None)
    monkeypatch.setattr(wa, "_allowed", lambda: True)
    page = wa.Page(None, MagicMock(), MagicMock())
    page.win = MagicMock()
    page.valid = lambda _: True
    page.stopped = lambda: False
    page.dc._user32.GetForegroundWindow.return_value = 42
    identity = ((42, 7), 8, 9)
    field = MagicMock()
    pattern = field.GetValuePattern.return_value
    pattern.Value = ""

    def fill(value):
        pattern.Value = value + "!" if changed else value

    pattern.SetValue.side_effect = fill
    field.BoundingRectangle.right = 100
    page.chat = lambda *_: (identity, field)
    button = page.win.ButtonControl.return_value
    button.IsOffscreen = False
    button.BoundingRectangle.left = 110
    invoke = button.GetInvokePattern.return_value.Invoke
    invoke.side_effect = lambda: setattr(pattern, "Value", "")
    result = page.send(dict(identity=identity, contact="Maya", message="Hi"))
    assert invoke.call_count == int(not changed)
    assert ("Submitted" in result) == (not changed)
