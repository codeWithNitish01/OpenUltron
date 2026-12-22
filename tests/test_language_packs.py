"""Language packs hold the words and voices: moving them out changed no behaviour."""

import re

import pytest

from ultron import languages, ultron_voice
from ultron.server import assistant_tools, ultron_brain

PT_YES = (
    "sim|isso|claro|pode|pode (mandar|enviar|ir)|manda( ver)?|beleza|ok|confirm(o|a)|"
    "com certeza|faz( isso)?|pode sim"
)
PT_NO = "n[aã]o|nem pensar|negativo|cancela(r)?|pare|para(?=[\\s.!,]*$)|espera|deixa (pra|para) l[aá]|deixa quieto"


def test_english_loads_first_and_checked_packs_after_it():
    checked = [c for c, p in languages.packs().items() if p["checked_by"]]
    assert checked == ["en", "hi", "pt"] and list(languages.packs())[0] == "en"


def test_the_confirmation_pattern_is_exactly_what_it_was_before_the_packs():
    old = (
        r"^\s*(yes|yeah|yep|yup|ok(ay)?|sure|send( it| now)?|go ahead|"
        r"confirm(ed)?|do it|"
        r"haan?|ha|ji|bhej( do|o)?|haan bhej( do)?|"
        + PT_YES
        + r")\b[\s.!,]*"
        r"((please|sir|ultron)[\s.!,]*){0,2}$"
    )
    assert ultron_brain._YES.pattern == old
    assert (
        ultron_brain._NO.pattern
        == r"^\s*(no|nope|nah|cancel|stop|don'?t|mat|nahi|rehne do|" + PT_NO + r")\b"
    )
    assert (
        ultron_brain._YES_AND.pattern
        == r"^\s*(yes|yeah|yep|ok(ay)?|sure|go ahead|haan?)\b[\s,.!]*(.*)$"
    )


@pytest.mark.parametrize(
    "said", ["yes", "Yes, please, Ultron", "haan bhej do", "ji", "go ahead sir"]
)
def test_yes_phrases_still_approve(said):
    assert ultron_brain._YES.match(said)


@pytest.mark.parametrize("said", ["ok what will that do", "open notepad", "nahi"])
def test_other_phrases_do_not_approve(said):
    assert not ultron_brain._YES.match(said)


def test_remember_forget_remind_words_are_unchanged():
    for kind, said in [
        ("remember", "please remember my plate"),
        ("remember", "yaad rakh lo"),
        ("forget", "forget the code"),
        ("forget", "bhool jao"),
        ("remind", "remind me at five"),
        ("remind", "yaad dila dena"),
    ]:
        assert re.search(rf"\b({languages.phrases(kind)})\b", said, re.I), said
    assert not re.search(rf"\b({languages.phrases('forget')})\b", "open my mail")
    assert assistant_tools.languages is languages


def test_the_hindi_voice_and_detection_come_from_the_pack():
    assert ultron_voice.HINDI_VOICE == "hi-IN-MadhurNeural"
    assert ultron_voice.is_hindi("नमस्ते सर")
    assert ultron_voice.is_hindi("Haan, sir, Vishal sir ne kiya hai. Koi aur baat?")
    assert not ultron_voice.is_hindi("Open my email and read the latest message.")


@pytest.mark.parametrize(
    "said",
    ["sim", "pode", "pode, ultron", "Pode mandar", "pode sim, Ultron", "manda ver", "Claro!", "com certeza"],
)
def test_portuguese_yes_phrases_approve(said):
    assert ultron_brain._YES.match(said)


@pytest.mark.parametrize(
    "said",
    ["não pode", "pode não", "pode apagar tudo", "vai", "claro que não", "isso não", "para mim", "sim, não"],
)
def test_portuguese_phrases_that_are_not_a_yes(said):
    assert not ultron_brain._YES.match(said)


@pytest.mark.parametrize("said", ["não", "Nao", "pare", "para", "Para!", "deixa pra lá", "deixa para lá", "deixa pra la", "nem pensar", "negativo", "não pode"])
def test_portuguese_no_phrases_refuse(said):
    assert ultron_brain._NO.match(said)


def test_portuguese_remember_forget_remind_words():
    for kind, said in [
        ("remember", "lembra que minha placa é ABC"),
        ("remember", "guarda isso"),
        ("forget", "esquece a senha"),
        ("remind", "me lembra de ligar amanhã"),
        ("remind", "me acorda às sete"),
    ]:
        assert re.search(rf"\b({languages.phrases(kind)})\b", said, re.I), said
    assert not re.search(rf"\b({languages.phrases('remember')})\b", "me lembra de ligar")


def _hits(kind, said):
    return re.search(rf"\b({languages.phrases(kind)})\b", said, re.I) is not None


def test_portuguese_no_does_not_swallow_a_yes_that_starts_with_para():
    assert not ultron_brain._NO.match("para mim, pode enviar")


@pytest.mark.parametrize(
    "said",
    ["não esquece que moro em Recife", "não esquece de pagar o boleto", "nao esqueça de tudo"],
)
def test_a_negated_esquecer_never_forgets(said):
    from ultron.server import assistant_tools as at

    assert not _hits("forget", said)
    assert at.run("forget", {"fact": "Recife"}, said) == (
        "Only forget things when the user asks."
    )


@pytest.mark.parametrize("said", ["esquece o meu endereço", "esqueça isso", "apaga isso"])
def test_a_plain_forget_still_forgets(said):
    assert _hits("forget", said)


def test_nao_esquece_que_remembers_and_nao_esquece_de_reminds():
    assert _hits("remember", "não esquece que moro em Recife")
    assert not _hits("remember", "não esquece de pagar o boleto amanhã")
    assert _hits("remind", "não esquece de pagar o boleto amanhã")
    assert _hits("remind", "não me deixa esquecer da reunião")
    assert not _hits("remind", "não esquece que moro em Recife")
    assert not _hits("remember", "me lembra que amanhã tem médico")


@pytest.mark.parametrize(
    "said", ["não me lembra disso amanhã", "não me avisa", "apaga o lembrete de amanhã"]
)
def test_negated_or_cancelled_reminders_do_not_authorize_one(said):
    from ultron.server import assistant_tools as at

    assert not _hits("remind", said)
    assert at.run("set_reminder", {"text": "x"}, said) == (
        "Only set reminders the user asked for."
    )


@pytest.mark.parametrize("said", ["me lembra de ligar", "cria um lembrete", "me acorda às sete"])
def test_asked_reminders_pass_the_authorization(said):
    from ultron.server import assistant_tools as at

    assert at.run("set_reminder", {"text": "x"}, said) != (
        "Only set reminders the user asked for."
    )


def test_the_portuguese_yes_and_cannot_approve_a_negation():
    question = "Vou clicar em Não salvar. Confirma?"
    for said in ["sim, não", "claro que não", "sim, não salvar"]:
        assert not ultron_brain._restates(said, question), said


@pytest.mark.parametrize(
    "name",
    ["Efetuar pagamento", "Autorizar pagamento", "Confirmar pagamento", "Pagar", "Pix"],
)
def test_portuguese_payment_buttons_need_a_yes(name):
    assert languages.guard("send", "delete").search(name)


@pytest.mark.parametrize(
    "name",
    ["Código de verificação", "Codigo de seguranca", "codigo de verificacao", "Senha"],
)
def test_portuguese_security_code_fields_are_never_typed_into(name):
    assert languages.guard("password").search(name)


@pytest.mark.parametrize("said", ["não apaga meu endereço", "não remova isso", "não apague isso"])
def test_a_negated_deletion_verb_never_forgets(said):
    from ultron.server import assistant_tools as at

    assert not _hits("forget", said)
    assert at.run("forget", {"fact": "endereço"}, said) == (
        "Only forget things when the user asks."
    )


@pytest.mark.parametrize(
    "said",
    [
        "cancele o lembrete de amanhã",
        "cancela esse lembrete",
        "cancela o alarme de amanhã",
        "apaga meu lembrete",
        "apague meu lembrete",
        "exclui o alarme",
    ],
)
def test_cancelling_a_reminder_or_alarm_does_not_authorize_one(said):
    from ultron.server import assistant_tools as at

    assert not _hits("remind", said)
    assert at.run("set_reminder", {"text": "x"}, said) == (
        "Only set reminders the user asked for."
    )


@pytest.mark.parametrize("said", ["cria um alarme para as sete", "põe um lembrete"])
def test_asking_for_a_reminder_or_alarm_still_authorizes_one(said):
    assert _hits("remind", said)


@pytest.mark.parametrize(
    "said", ["não esquece da reunião amanhã", "não esquece do médico", "não esqueça dos remédios"]
)
def test_nao_esquece_da_do_reminds_and_does_not_remember(said):
    assert _hits("remind", said)
    assert not _hits("remember", said)
    assert not _hits("forget", said)


@pytest.mark.parametrize(
    "name",
    ["Código de autenticação", "codigo de autenticacao", "Codigo de autenticação"],
)
def test_authentication_code_fields_are_never_typed_into(name):
    assert languages.guard("password").search(name)
