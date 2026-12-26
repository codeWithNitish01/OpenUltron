"""An accent can be one character or a letter plus a mark; both must count the same."""

import sys
import unicodedata

import pytest

from ultron import languages
from ultron.server import assistant_tools, ultron_brain


def _split(text):
    """The same text with every accent as a separate mark."""
    split = unicodedata.normalize("NFD", text)
    assert split != text
    return split


@pytest.fixture
def desktop():
    if sys.platform != "win32":
        pytest.skip("desktop_control needs Windows")
    from ultron.server import desktop_control

    return desktop_control


@pytest.fixture
def approve(monkeypatch):
    """What Ultron answers to `said` while "Click Enviar?" waits for a yes."""

    class Desk:
        __name__ = "desk"

        def execute(self, action, args):
            return "clicked"

    monkeypatch.setattr(ultron_brain, "_modules", lambda: [Desk()])
    monkeypatch.setattr(ultron_brain, "log_action", lambda *a: None)
    draft = {"kind": "pc", "mod": "desk", "action": "click", "args": {}}
    draft["say"] = "I'm about to click Enviar. Say yes to click it, or cancel."
    return lambda said: ultron_brain._approved("t-accents", draft, said)


def test_every_pack_is_written_with_whole_accents():
    for code, pack in languages.packs().items():
        for key, value in pack.items():
            if isinstance(value, str):
                assert unicodedata.is_normalized("NFC", value), (code, key)


def test_a_yes_or_a_no_counts_either_way(approve):
    assert approve("sí") == approve(_split("sí")) == "clicked"
    assert approve("cancélalo") == approve(_split("cancélalo")) == "Okay, cancelled."
    assert approve(_split("ok, não")) is None


@pytest.mark.parametrize("name", ["Cerrar sesión", "Löschen", "Désinstaller"])
def test_risky_buttons_ask_first_either_way(desktop, name):
    assert desktop._is_risky(name) and desktop._is_risky(_split(name))


def test_other_names_are_known_either_way(desktop):
    assert desktop._is_outbound(_split("Veröffentlichen"))
    assert desktop._is_search(_split("Búsqueda"))
    assert desktop._is_risky("Cerrar \u00a0 sesión")
    assert not desktop._is_risky(_split("Configuración"))


@pytest.mark.parametrize(
    "field", ["Contraseña", "Código de seguridad", "Código  de verificación"]
)
def test_password_fields_are_refused_either_way(desktop, field):
    assert desktop._is_secret(field) and desktop._is_secret(_split(field))


def test_extra_spaces_do_not_hide_a_no():
    refused = assistant_tools.REFUSED["forget"]
    for said in ("no olvide mi cita", "no  olvide mi cita", "no\tolvide mi cita"):
        assert assistant_tools.run("forget", {"fact": "cita"}, said) == refused


def test_a_reminder_can_be_asked_for_either_way():
    for said in ("avíseme a las 5", _split("avíseme a las 5")):
        got = assistant_tools.run("set_reminder", {"text": "x"}, said)
        assert got.startswith("I need what to remind about")  # past the gate
