import sys

import pytest

from ultron import system_language as s


@pytest.mark.parametrize(
    ("tag", "want"),
    [("pt_BR", "pt"), ("hi_IN", "hi"), ("en_GB", "en"), ("fr_FR", "en"), ("", "en")],
)
def test_system_language(monkeypatch, tag, want):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(s.locale, "getlocale", lambda: (tag or None, "UTF-8"))
    assert s.system_language() == want


@pytest.mark.skipif(sys.platform != "win32", reason="Windows UI language")
def test_windows_ui_language_is_one_ultron_has():
    assert s.system_language() in s.SUPPORTED


@pytest.mark.parametrize(
    ("env", "model", "want"),
    [
        ("", "small", "pt"),
        ("hi", "base.en", "hi"),
        (None, "base.en", "en"),
        (None, "small", "pt"),
    ],
)
def test_the_desktop_microphone_language(monkeypatch, env, model, want):
    ultron_desktop = pytest.importorskip("ultron.ultron_desktop")

    monkeypatch.setattr(ultron_desktop, "system_language", lambda: "pt")
    monkeypatch.setenv("ULTRON_DESKTOP_STT", model)
    if env is None:
        monkeypatch.delenv("ULTRON_STT_LANGUAGE", raising=False)
    else:
        monkeypatch.setenv("ULTRON_STT_LANGUAGE", env)
    assert ultron_desktop._stt_language() == want
