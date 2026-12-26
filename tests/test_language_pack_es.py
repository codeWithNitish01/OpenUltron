"""The Spanish pack: what a Spanish speaker says approves, refuses or asks for."""

import re
import sys

import pytest

from ultron import languages
from ultron.server import assistant_tools, ultron_brain

# desktop_control drives Windows, so its button checks run there only.
_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop control")


def _dc():
    from ultron.server import desktop_control

    return desktop_control


def _hits(kind, said):
    return re.search(rf"\b({languages.phrases(kind)})\b", said, re.I) is not None


@pytest.mark.parametrize(
    "said",
    [
        "sí",
        "Si.",
        "¡Sí!",
        "sí, por favor",
        "Sí señor",
        "sí, dale",
        "claro que sí",
        "dale",
    ]
    + ["Listo.", "hágale", "hazlo", "envíalo", "mándala", "de una", "Confirmo, Ultron"]
    + ["de acuerdo", "por supuesto", "adelante, por favor"],
)
def test_yes_approves(said):
    assert ultron_brain._YES.match(said)


@pytest.mark.parametrize(
    "said",
    [
        "sí, no",
        "sí pero no",
        "claro que no",
        "si puedes, espera",
        "sí, espera",
        "listo no",
    ]
    + ["dale borrar a todo", "de una vez no", "no, dale", "sin", "siempre", "¿sí o no?"]
    + ["envíalo mañana", "por supuesto que no", "bueno", "ajá", "¿listo para qué?"],
)
def test_anything_else_is_not_a_yes(said):
    assert not ultron_brain._YES.match(said)


@pytest.mark.parametrize(
    "said",
    [
        "no",
        "No, gracias",
        "cancela",
        "cancélalo",
        "cancelar",
        "cancele",
        "para",
        "¡Para!",
    ]
    + ["detente", "espera", "espere", "mejor no", "todavía no", "aún no", "déjalo así"]
    + ["ni se te ocurra", "olvídalo", "negativo"],
)
def test_no_refuses(said):
    assert ultron_brain._NO.match(said)
    assert not ultron_brain._YES.match(said)


@pytest.mark.parametrize("said", ["para mí está bien", "paralelo", "nota", "altavoz"])
def test_words_that_only_look_like_a_no(said):
    assert not ultron_brain._NO.match(said)


@pytest.mark.parametrize(
    "said", ["sí, no", "sí, para", "sí, espera", "si cierras la calculadora"]
)
def test_a_longer_spanish_yes_never_restates(said):
    question = "Sí o no: ¿espera para cerrar la calculadora si no cierras otra?"
    assert not ultron_brain._restates(said, question)


@pytest.mark.parametrize(
    "said",
    ["recuerda que mi placa es ABC", "Recuerde que vivo en Bogotá", "anota esto"]
    + ["no olvides que soy alérgico", "no se te olvide que soy alérgico", "toma nota"]
    + ["ten en cuenta que trabajo de noche", "acuérdate de que soy vegetariano"],
)
def test_remember(said):
    assert _hits("remember", said)
    assert not _hits("forget", said)


@pytest.mark.parametrize(
    "said",
    ["recuérdame llamar a mamá", "no olvides llamar a mamá", "¿qué recuerdas de mí?"],
)
def test_not_remember(said):
    assert not _hits("remember", said)


@pytest.mark.parametrize(
    "said",
    ["olvida mi dirección", "olvídalo", "olvide mi dirección", "borra eso", "bórralo"]
    + ["borre mi dirección", "elimina ese dato", "elimínelo", "¿puedes borrar eso?"],
)
def test_forget(said):
    assert _hits("forget", said)


@pytest.mark.parametrize(
    "said",
    [
        "no olvides mi dirección",
        "no olvide mi dirección",
        "no borres eso",
        "no borre eso",
    ]
    + ["no lo borre", "no me la borre", "no se me olvida", "nunca se me olvida"]
    + ["no elimine nada", "no puedes borrar eso", "se me olvidó la cita"],
)
def test_a_negated_forget_never_forgets(said):
    assert (
        assistant_tools.run("forget", {"fact": "dirección"}, said)
        == (assistant_tools.REFUSED["forget"])
    )


@pytest.mark.parametrize(
    "said",
    ["recuérdame llamar a mamá", "Recuerdame pagar la luz", "recuérdeme la cita"]
    + [
        "¿me recuerdas pagar el recibo?",
        "avísame a las cinco",
        "despiértame a las seis",
    ]
    + ["pon una alarma a las seis", "ponme un recordatorio", "crea un recordatorio"]
    + ["necesito una alarma", "no olvides llamar a mamá", "no me dejes olvidar la cita"]
    + [
        "que no se me olvide la cita",
        "¿puedes recordarme la cita?",
        "acuérdame de la cita",
    ],
)
def test_remind(said):
    assert _hits("remind", said)
    # Authorised: the next check, on what and when, is the one that answers.
    assert assistant_tools.run("set_reminder", {}, said).startswith("I need what")


@pytest.mark.parametrize(
    "said",
    ["no me recuerdes eso", "no me avises", "no me despiertes", "cancela la alarma"]
    + ["borra el recordatorio", "quita la alarma", "no quiero una alarma"]
    + ["no ponga una alarma", "no olvides que soy alérgico", "¿sonó la alarma?"],
)
def test_a_negated_or_cancelled_reminder_sets_none(said):
    assert (
        assistant_tools.run("set_reminder", {"text": "x"}, said)
        == (assistant_tools.REFUSED["remind"])
    )


@pytest.mark.parametrize(
    "name",
    ["Enviar", "Reenviar", "Finalizar compra", "Confirmar pago", "Pagar con PSE", "PSE"]
    + ["Comprar ahora", "Realizar pedido", "Transferencia", "Autorizar", "Suscribirse"]
    + ["Firmar", "Comentar"],
)
@_windows
def test_buttons_that_send_or_pay_ask_first(name):
    assert _dc()._is_risky(name) and _dc()._is_outbound(name)


@pytest.mark.parametrize(
    "name",
    ["Eliminar", "Vaciar papelera", "Descartar cambios", "No guardar", "Restablecer"]
    + ["Desactivar cuenta", "Quitar", "Reemplazar", "Cancelar suscripción", "Anular"],
)
@_windows
def test_buttons_that_destroy_ask_first(name):
    assert _dc()._is_risky(name)


@pytest.mark.parametrize(
    "name",
    ["Guardar", "Abrir", "Siguiente", "Cancelar", "Configuración", "Pagina", "Firma"],
)
@_windows
def test_harmless_buttons_stay_free(name):
    assert not _dc()._is_risky(name)


@pytest.mark.parametrize(
    "name",
    [
        "Contraseña",
        "Contrasena",
        "Clave dinámica",
        "Código de seguridad",
        "CVC",
        "Token",
    ]
    + ["Codigo de verificacion", "Código de autenticación", "Número de tarjeta"],
)
def test_secret_fields_are_never_typed_into(name):
    assert languages.guard("password").search(name)


@pytest.mark.parametrize("name", ["Buscar", "Búsqueda", "Busqueda", "Buscador"])
@_windows
def test_search_boxes(name):
    assert _dc()._is_search(name)
