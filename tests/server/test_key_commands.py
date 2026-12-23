import pytest

from ultron.server import ultron_brain
from ultron.server.key_commands import parse


@pytest.mark.parametrize(
    "said, keys",
    [
        ("new tab", "ctrl+t"),
        ("Yeni sekme.", "ctrl+t"),
        ("next tab", "ctrl+tab"),
        ("SONRAKİ SEKME", "ctrl+tab"),
        ("previous tab", "ctrl+shift+tab"),
        ("önceki sekme", "ctrl+shift+tab"),
        ("reopen closed tab", "ctrl+shift+t"),
        ("kapatılan sekmeyi aç", "ctrl+shift+t"),
        ("page down", "pagedown"),
        ("sayfa aşağı", "pagedown"),
        ("page up", "pageup"),
        ("sayfa yukarı", "pageup"),
        ("go back", "alt+left"),
        ("geri git", "alt+left"),
        ("go forward", "alt+right"),
        ("İLERİ GİT", "alt+right"),
    ],
)
def test_commands(said, keys):
    assert parse(said) == keys


@pytest.mark.parametrize(
    "said", ["", "don't open a new tab", "new tab please now", "tab", "geri"]
)
def test_whole_sentence_only(said):
    assert parse(said) is None


def test_the_brain_presses_the_keys_itself(monkeypatch):
    pressed = []
    monkeypatch.setattr(ultron_brain, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(
        ultron_brain, "_run_tool", lambda c, n, a, s="": pressed.append((n, a)) or "ok"
    )
    assert ultron_brain._instant("t", "yeni sekme") == "ok"
    assert pressed == [("desktop_keys", {"keys": "ctrl+t"})]
