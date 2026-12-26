"""Any language: heard, answered and spoken, with the same safety as in English."""

import re
from pathlib import Path

import pytest

from ultron import languages, ultron_voice
from ultron.server import ultron_brain

HUD = Path(__file__).parents[1] / "frontend" / "src" / "lib" / "languages.ts"
OTHERS = [p for p in languages.packs().values() if p["code"] not in ("en", "hi")]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("ULTRON_STT_LANGUAGE", "ULTRON_REPLY_LANGUAGE", "ULTRON_VOICE"):
        monkeypatch.delenv(name, raising=False)


def test_the_hud_lists_every_pack():
    listed = re.findall(
        r"tag: '([^']+)', name: '([^']+)', native: '([^']+)'",
        HUD.read_text(encoding="utf-8"),
    )
    packs = {
        ("-".join(p["tts_voice"].split("-")[:2]), p["name"], p["native_name"])
        for p in OTHERS
    }
    assert set(listed) == packs and len(listed) == len(packs)


def test_an_unchecked_pack_cannot_approve_anything(monkeypatch):
    draft = {**languages.get("de"), "yes": "ja", "yes_and": "ja"}
    monkeypatch.setattr(languages, "packs", lambda: {"de": draft})
    assert languages.phrases("yes") == ""
    draft["checked_by"] = "@a-speaker"
    assert languages.phrases("yes") == "ja"


@pytest.mark.parametrize("word", ["ja", "oui", "да", "はい", "evet"])
def test_unchecked_yes_words_do_not_approve(word):
    assert not ultron_brain._YES.match(word)


@pytest.mark.parametrize(
    "name",
    ["Senden", "Jetzt kaufen", "Supprimer", "Eliminar", "Удалить", "إرسال", "送信する"]
    + ["发送消息", "삭제", "हटाएं", "Gönder", "Move file to Papierkorb"]
    # Turkish adds endings to the word (found by a Turkish speaker)
    + ["Gönderin", "İlet", "Onayla", "Siparişi onayla", "Tweetle"]
    + ["Silin", "Boşalt", "Sıfırla"],
)
def test_risky_buttons_are_known_in_other_languages(name):
    assert languages.guard("send", "delete").search(name)


@pytest.mark.parametrize(
    "name", ["Silver", "Settings", "Reels", "Play", "Pagan", "Weiter", "再生", "Поиск"]
)
def test_harmless_buttons_stay_free(name):
    assert not languages.guard("send", "delete").search(name)


@pytest.mark.parametrize(
    "name",
    ["Passwort", "Mot de passe", "Пароль", "パスワード"]
    + ["Şifreniz", "Şifrenizi girin", "Parolanız"],
)
def test_password_fields_are_known(name):
    assert languages.guard("password").search(name)


@pytest.mark.parametrize(
    ("text", "lang", "voice"),
    [
        ("Guten Tag", "de-DE", "de-DE"),
        ("Guten Tag", "de", "de-DE"),
        ("Good day", "en-IN", "en-US"),
        ("नमस्ते", "", "hi-IN"),
        ("नमस्ते", "de-DE", "hi-IN"),
        ("नमस्कार", "mr-IN", "mr-IN"),
        ("Привет", "", "ru-RU"),
        ("Привет", "uk-UA", "ru-RU"),
        ("Київ", "", "uk-UA"),
        ("東京です", "", "ja-JP"),
        ("你好", "", "zh-CN"),
        ("سلام", "", "ar-SA"),
        ("Ne seçmek istersin, ki?", "tr-TR", "tr-TR"),
    ],
)
def test_each_language_gets_its_own_voice(text, lang, voice):
    assert ultron_voice.voice_for(text, None, lang).startswith(voice)


def test_a_voice_the_user_chose_wins(monkeypatch):
    assert ultron_voice.voice_for("Hallo", "de-DE-Other", "de") == "de-DE-Other"
    monkeypatch.setenv("ULTRON_VOICE", ultron_voice.VOICE)
    assert ultron_voice.voice_for("Hallo", None, "de") == ultron_voice.VOICE


def test_one_setting_switches_the_orb(monkeypatch):
    desktop = pytest.importorskip("ultron.ultron_desktop")
    monkeypatch.setenv("ULTRON_STT_LANGUAGE", "de")
    assert "Always reply in German" in desktop.Brain.system_prompt()
    assert ultron_voice.voice_for("Hallo").startswith("de-DE")
    monkeypatch.setenv("ULTRON_REPLY_LANGUAGE", "French")
    assert "Always reply in French" in desktop.Brain.system_prompt()


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("Hi there. More", "Hi there."),
        ("こんにちは。元気", "こんにちは。"),
        ("नमस्ते। और", "नमस्ते।"),
        ("It is 3.5 now", None),
    ],
)
def test_sentences_end_in_every_script(text, first):
    desktop = pytest.importorskip("ultron.ultron_desktop")
    m = re.match(desktop._SENTENCE, text)
    assert (m and m.group(1)) == first


def test_forgetting_and_reminders_need_the_users_own_words():
    from ultron.server import assistant_tools as at

    assert (
        at.run("forget", {"fact": "my car"}, "what's the time")
        == (at.REFUSED["forget"])
    )
    assert (
        at.run("set_reminder", {"text": "call mum"}, "nice weather")
        == (at.REFUSED["remind"])
    )


def test_the_hud_voice_speaks_the_chosen_language(monkeypatch):
    asked = []

    def synth(text, lang=""):
        asked.append((text, lang))
        return [0.0] * 16, 16000

    monkeypatch.setattr(ultron_brain, "_check", lambda *_a, **_k: None)
    monkeypatch.setattr(ultron_voice, "synth", synth)
    monkeypatch.setattr(ultron_voice, "wav_bytes", lambda *_a: b"RIFF")  # no soundfile
    req = ultron_brain._SpeakRequest(text="Hallo", lang="de")
    ultron_brain.ultron_speak(req, None)
    assert asked == [("Hallo", "de")]


def test_the_orb_speaks_replies_in_any_script(monkeypatch):
    pytest.importorskip("tkinter")
    d = pytest.importorskip("ultron.ultron_desktop")

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def raise_for_status(self):
            pass

        def iter_text(self):
            yield from ("你好。", "世界！", "Hi")

    spoken = []
    monkeypatch.setattr(d.httpx, "stream", lambda *_a, **_k: Reply())
    monkeypatch.setattr(d, "_persona", lambda t: t)
    mouth = d.Mouth.__new__(d.Mouth)
    mouth.gen, mouth.q = 0, type("Q", (), {"put": lambda _s, x: spoken.append(x)})()
    brain = d.Brain.__new__(d.Brain)
    brain.mouth, brain.history = mouth, []
    monkeypatch.setattr(d.Brain, "system_prompt", classmethod(lambda _c: ""))
    brain.ask("hello")
    assert [t for _g, t in spoken] == ["你好。", "世界！", "Hi"]


@pytest.mark.parametrize(
    "said",
    [
        "mujhe 9:40 pe yaad dilana",
        "9:40 pe bata dena",
        "mujhe 7 baje jaga dena",
        "मुझे 9:40 पर याद दिलाना",
        "9:40 पर बता देना",
        "मुझे 7 बजे जगा देना",
        "9 बजे अलार्म लगा दो",
        "याद दिला दो",
        "tell me at 9:40",
        "let me know at 9:40",
        "remind me at 9",
        "set an alarm",
    ],
)
def test_a_reminder_asked_for_in_hindi_or_english_is_set(said):  # issue 352
    from ultron.server import assistant_tools as at

    assert at._said(said, "remind")


@pytest.mark.parametrize(
    "said",
    [
        "what's the time",
        "¿sonó la alarma?",
        "yaad hai?",
        "bata do kya hua",
        "kal ke baare mein bata dena",
        "tell me at what time it opens",
    ],
)
def test_no_reminder_without_asking(said):
    from ultron.server import assistant_tools as at

    assert not at._said(said, "remind")


def test_a_refusal_says_nothing_was_done():
    from ultron.server import assistant_tools as at

    assert all(text.startswith("NOT ") for text in at.REFUSED.values())


def test_korean_reminder_words_need_a_time(monkeypatch):  # 4Benny, issue 352
    from ultron import languages
    from ultron.server import assistant_tools as at

    ko = languages.packs()["ko"]
    monkeypatch.setitem(languages.packs(), "ko", {**ko, "checked_by": "test"})
    assert at._said("9시 40분에 알려 줘", "remind")
    assert at._said("내일 아침에 깨워 줘", "remind")
    assert not at._said("오늘 날씨 알려 줘", "remind")
