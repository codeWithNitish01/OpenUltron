"""Turkish: the words that approve or cancel, and which voice reads a reply."""

from types import SimpleNamespace

import pytest

from ultron.server import ultron_brain as b
from ultron.ultron_voice import is_hindi


@pytest.mark.parametrize(
    "said", ["evet", "Evet.", "tamam", "olur", "aynen", "onaylıyorum"]
)
def test_yes(said):
    assert b._YES.match(said)


@pytest.mark.parametrize("said", ["hayır", "HAYIR", "iptal", "dur", "yok"])
def test_no(said):
    assert b._NO.match(said) and not b._YES.match(said)


@pytest.mark.parametrize("said", ["evet ama önce bekle", "yoksa sonra"])
def test_neither(said):
    assert not b._YES.match(said) and not b._NO.match(said)


@pytest.mark.parametrize("said, ran", [("evet", True), ("hayır", False)])
def test_pending_action(monkeypatch, said, ran):
    done = []
    fake = SimpleNamespace(__name__="fake", execute=lambda a, x: done.append(a))
    monkeypatch.setattr(b, "_modules", lambda: (fake,))
    monkeypatch.setattr(b, "log_action", lambda *a: None)
    draft = {"kind": "pc", "action": "go", "args": {}, "mod": "fake", "say": "Go?"}
    reply = b._approved("t", draft, said)
    assert bool(done) is ran
    assert ran or reply == "Okay, cancelled."


def test_turkish_is_not_read_as_hindi():
    assert not is_hindi("Ne seçmek istersin?")
    assert not is_hindi("Ne var ki bunda?")
    assert is_hindi("haan sir, koi aur baat")


def test_only_letters_unique_to_turkish_pick_the_turkish_voice():
    from ultron.ultron_voice import HINDI_VOICE, TURKISH_VOICE, VOICE, pick_voice

    for english in ("Müller wrote about Gödel.", "A façade of glass."):
        assert pick_voice(english) == VOICE
    assert pick_voice("Bugün hava çok güzel, değil mi?") == TURKISH_VOICE
    assert pick_voice("Işık yandı.") == TURKISH_VOICE
    assert pick_voice("kya haal hai") == HINDI_VOICE


SHORT = [
    "Merhaba efendim.",
    "Bugün hava güzel.",
    "Alarm kuruldu.",
    "Saat sekiz.",
    "Evet efendim.",
]


@pytest.mark.parametrize("text", SHORT)
def test_the_chosen_language_picks_the_voice_for_short_replies(text):
    from ultron.ultron_voice import TURKISH_VOICE, pick_voice

    assert pick_voice(text, lang="tr-TR") == TURKISH_VOICE


def test_english_and_hindi_replies_keep_their_voices():
    from ultron.ultron_voice import HINDI_VOICE, TURKISH_VOICE, VOICE, pick_voice

    for lang in ("", "en-US", "hi-IN"):
        assert pick_voice("Good morning, sir.", lang=lang) == VOICE
        assert pick_voice("नमस्ते सर", lang=lang) == HINDI_VOICE
    assert pick_voice("नमस्ते सर", lang="tr-TR") == HINDI_VOICE
    assert pick_voice("Bugün hava çok güzel, değil mi?") == TURKISH_VOICE


def test_speak_takes_the_language_and_not_a_voice(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ultron import ultron_voice

    seen = []

    def synth(text, voice=None, lang=""):
        seen.append((voice, lang))
        raise OSError("offline")

    monkeypatch.setattr(ultron_voice, "synth", synth)
    monkeypatch.setattr(b, "_check", lambda *a, **k: None)
    app = FastAPI()
    app.include_router(b.ultron_router)
    TestClient(app).post(
        "/v1/ultron/speak", json={"text": "Saat sekiz.", "lang": "tr-TR", "voice": "x"}
    )
    assert seen == [(None, "tr-TR")]
