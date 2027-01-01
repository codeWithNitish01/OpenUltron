"""The French pack: what a French speaker says approves, refuses or asks for."""

import pytest

from ultron import languages
from ultron.languages import ui
from ultron.server import assistant_tools, ultron_brain


@pytest.mark.parametrize(
    "said",
    ["oui", "Oui.", "oui, vas-y", "oui allez-y", "c'est bon, envoie", "je confirme"]
    + ["C’est bon, envoyez", "d'accord, fais-le", "d'accord, faites-le"]
    + ["oui, s'il te plaît", "Oui, s’il vous plaît.", "oui, envoie", "oui envoyez"]
    + ["vas-y", "Allez-y !"],
)
def test_yes_approves(said):
    assert ultron_brain._YES.match(said)


@pytest.mark.parametrize(
    "said",
    ["ouais", "d'accord", "c'est bon", "oui, non", "oui mais attends", "ouille"]
    + ["oui, arrête", "je confirme demain", "d'accord, ne fais pas ça", "envoie"]
    + ["oui, n'envoie pas", "oui, envoie pas", "n'y vas pas", "vas-y doucement"]
    + ["s'il te plaît", "oui, s'il te plaît, attends"],
)
def test_anything_else_is_not_a_yes(said):
    assert not ultron_brain._YES.match(said)
    assert not ultron_brain._restates(said, "Oui: je confirme, attends, envoie demain?")


@pytest.mark.parametrize(
    "said",
    ["non", "non, annule", "Non, annulez", "arrête", "arrêtez", "arrete", "stop"]
    + ["laisse tomber", "laissez tomber", "ne fais pas ça", "ne faites pas ça"]
    + ["n'envoie pas", "N’envoyez pas", "ne l'envoie pas", "ne supprime pas"]
    + ["ne le supprimez pas", "non merci", "pas maintenant", "surtout pas"]
    + ["annule", "Annulez."],
)
def test_no_refuses(said):
    assert ultron_brain._NO.match(said)
    assert not ultron_brain._YES.match(said)


@pytest.mark.parametrize(
    "said",
    ["souviens-toi que je suis allergique", "souvenez-vous que j'habite à Lyon"]
    + ["retiens que ma plaque est ABC", "retenez qu'il vient lundi"]
    + ["note que le code est bleu", "notez que je pars"],
)
def test_remember(said):
    assert assistant_tools._said(said, "remember")
    assert not assistant_tools._said(said, "forget")


@pytest.mark.parametrize(
    "said", ["je note que tu es en retard", "ne note pas que je pars", "une bonne note"]
)
def test_not_remember(said):
    assert not assistant_tools._said(said, "remember")


@pytest.mark.parametrize(
    "said", ["oublie mon adresse", "oubliez ça", "efface ce souvenir", "effacez tout"]
)
def test_forget(said):
    assert assistant_tools._said(said, "forget")


@pytest.mark.parametrize(
    "said",
    ["n'oublie pas mon adresse", "n’oubliez pas", "ne l'efface pas", "j'oublie tout"]
    + ["ne les oublie pas", "ne nous oubliez pas", "j'ai oublié mon adresse"],
)
def test_a_negated_forget_never_forgets(said):
    assert (
        assistant_tools.run("forget", {"fact": "adresse"}, said)
        == (assistant_tools.REFUSED["forget"])
    )


@pytest.mark.parametrize(
    "said",
    ["rappelle-moi de payer le loyer", "rappelez-moi d'appeler Paul"]
    + ["fais-moi penser à sortir le pain", "faites-moi penser au rendez-vous"]
    + ["rappelle-moi à 18 h de sortir", "rappelez-moi à 18h30 d'appeler Paul"]
    + ["rappelle-moi demain de payer", "rappelle-moi demain à 8 heures de partir"],
)
def test_remind(said):
    # Authorised: the next check, on what and when, is the one that answers.
    assert assistant_tools.run("set_reminder", {}, said).startswith("I need what")


@pytest.mark.parametrize(
    "said",
    ["rappelle-moi", "ne me rappelle pas de payer", "je pense à toi"]
    + ["rappelle-moi demain", "rappelle-moi à 18 h"],
)
def test_not_remind(said):  # "rappelle-moi" alone also means "call me back"
    assert not assistant_tools._said(said, "remind")


@pytest.mark.parametrize(
    "kind, name",
    [("send", "Envoyez"), ("send", "Publie"), ("send", "Paye maintenant")]
    + [("send", "Envoie"), ("send", "Paie"), ("delete", "Supprime")]
    + [("search", "Recherche")]
    + [("delete", "Supprimez"), ("delete", "Efface tout"), ("search", "Cherche")]
    + [("password", "Mots de passe"), ("password", "Mot de passe")],
)
def test_button_words(kind, name):
    assert languages.guard(kind).search(name)


def test_every_question_says_what_to_answer():
    asked = [s for s in ui._load("fr")[0]["sentences"].values() if "ou annule" in s]
    assert len(asked) > 20
    for sentence in asked:
        assert "Dis oui" in sentence or "Dis « oui, envoie »" in sentence


def test_ultrons_own_examples_work():
    for yes in ("oui", "oui, envoie", "oui, s’il te plaît, Ultron"):
        assert ultron_brain._YES.match(languages.plain(yes)), yes
    for no in ("annule", "non, annule ça, Ultron"):
        assert ultron_brain._NO.match(no), no


def test_what_the_action_log_says():
    assert (
        ui.say("I can't see a window for Calculator. Is it open?", "fr")
        == "Je ne vois pas de fenêtre pour Calculator. Est-ce que l’appli est ouverte ?"
    )
    assert (
        ui.say("Scrolled up in Word.", "fr")
        == "J’ai fait défiler vers le haut dans Word."
    )
