"""Ultron's own sentences in the user's language: every question it asks before a risky
action is translated, says the same thing, and never changes what gets approved."""

import ast
import json
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron import languages
from ultron.languages import ui
from ultron.server import assistant_tools, ultron_brain

SERVER = Path(ultron_brain.__file__).parent
FILES = sorted(ui._DIR.glob("*.json"))
CODES = [f.stem for f in FILES]
JSON = {"Origin": "http://127.0.0.1:5173", "Host": "127.0.0.1:8001"}

# What a value in a question can be, when it isn't a name to leave alone.
CHOICES = {
    "action": ["sleep", "restart", "shut down"],
    "verb": ["enable", "disable"],
    "app or 'the active window'": ["Notepad", "the active window"],
    "why": ["the “Post” button"],
    "'es' if len(procs) > 1 else ''": ["", "es"],
}


def _questions() -> list[str]:
    """Every {"confirm": f"…"} in the server's code, once per way it can read. A name
    in it becomes ⟦0⟧, ⟦1⟧…, so a test can see where each one ends up."""
    found = []
    for path in SERVER.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Dict):
                continue
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant) and key.value == "confirm":
                    found += _ways(value)
    return found


def _ways(node: ast.expr) -> list[str]:
    if isinstance(node, ast.BinOp):  # "…" + (" and nuclei" if … else "") + "…"
        return [a + b for a in _ways(node.left) for b in _ways(node.right)]
    if isinstance(node, ast.IfExp):
        return _ways(node.body) + _ways(node.orelse)
    if isinstance(node, ast.Constant):
        return [node.value]
    assert isinstance(node, ast.JoinedStr), ast.dump(node)
    ways, names = [""], 0
    for part in node.values:
        if isinstance(part, ast.Constant):
            options = [part.value]
        else:
            code = ast.unparse(part.value)
            if code.startswith("_reads("):
                options = ["", f" (it reads “⟦{names}⟧”)"]
            else:
                options = CHOICES.get(code, [f"⟦{names}⟧"])
            names += 1
        ways = [w + o for w in ways for o in options]
    # f"{action} … {action}" is one choice, not two
    return [
        w
        for w in ways
        if len({a for a in CHOICES["action"] if re.search(rf"\b{a}\b", w)}) <= 1
    ]


def test_the_questions_are_found():
    assert len(_questions()) > 20


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("question", _questions())
def test_every_question_is_translated_with_its_names_in_order(code, question):
    said = ui.say(question, code)
    assert said != question
    assert re.findall("⟦.⟧", said) == re.findall("⟦.⟧", question)
    assert not re.search(r"\b(say yes|or cancel|the|it reads)\b", said, re.I), said


@pytest.mark.parametrize("path", FILES, ids=CODES)
def test_a_translation_keeps_every_value(path):
    for english, other in json.loads(path.read_text("utf-8"))["sentences"].items():
        assert re.findall(r"\{\w+\}", english) == re.findall(r"\{\w+\}", other)


def _tool_names() -> set[str]:
    """Read from the code: desktop_control can only be imported on Windows."""
    names = set()
    for path in SERVER.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "_fn":
                names.add(ast.literal_eval(node.args[0]))
            elif isinstance(node, ast.Dict):
                row = {ast.unparse(k): v for k, v in zip(node.keys, node.values) if k}
                if "'parameters'" in row and isinstance(
                    row.get("'name'"), ast.Constant
                ):
                    names.add(row["'name'"].value)
    return names


@pytest.mark.parametrize("code", CODES)
def test_every_tool_has_a_name_and_a_description(code):
    assert _tool_names() == set(ui._load(code)[0]["tools"])


def test_only_languages_with_a_file_change_anything():
    text = "Okay, cancelled."
    for lang in ("", "en", "en-GB", "de-DE", "../es", "es/../es"):
        assert ui.say(text, lang) == text
        assert ui.tool("open_app", lang) is None
    assert ui.say(text, "es") == ui.say(text, "es-CO") == "Bien, cancelado."


def test_the_models_words_are_left_alone():
    for text in ("", " ", "I'm about to explain how rain forms.", "Hola, señor."):
        assert ui.say(text, "es") == text
    assert ui.say(" Okay, cancelled. ", "es") == " Bien, cancelado. "


def test_a_button_name_cannot_hide_the_question():
    """A page can call a button anything, also half of Ultron's sentence: the name and
    the window still show, and the question still ends with what to say."""
    asked = (
        "I'm about to click “OK” in Bank. That may {window}” in Edge. That may delete, "
        "send, buy, install or change something. Say yes to click it, or cancel."
    )
    said = ui.say(asked, "es")
    assert "OK" in said and "That may {window}” in Edge" in said
    assert said.endswith("Di sí para hacer clic, o cancela.")


def test_the_words_it_asks_for_are_understood():
    for yes in ("sí", "envíalo"):
        assert ultron_brain._YES.match(languages.plain(yes)), yes
    assert ultron_brain._NO.match("cancela")


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda text: False)
    monkeypatch.setattr(assistant_tools, "remember_said", said.append)
    monkeypatch.setattr(ultron_brain, "_tools_off", lambda: set())
    monkeypatch.setattr(ultron_brain, "log_action", lambda *a: logged.append(a))
    said.clear()
    logged.clear()
    yield TestClient(app, headers=JSON)
    ultron_brain._DRAFTS.clear()


said: list[str] = []
logged: list[tuple] = []


def _pending(conv: str) -> None:
    ultron_brain._DRAFTS[conv] = {
        "ts": ultron_brain.time.time(),
        "kind": "pc",
        "tool": "move_file",
        "mod": assistant_tools.__name__,
        "say": "I'm about to move a.txt to Documents. Say yes to move it, or cancel.",
        "action": "move_file",
        "args": {"path": "a.txt", "to": "Documents"},
    }


@pytest.mark.parametrize("route", ["reply", "reply/stream"])
def test_a_yes_in_spanish_runs_the_action_and_answers_in_spanish(
    client, monkeypatch, route
):
    ran = []
    monkeypatch.setattr(ultron_brain, "_modules", lambda: (assistant_tools,))
    monkeypatch.setattr(
        assistant_tools,
        "execute",
        lambda action, args: ran.append(action) or "Moved a.txt to Documents.",
    )
    _pending("t")
    r = client.post(
        f"/v1/ultron/{route}",
        json={
            "conversation_id": "t",
            "messages": [{"role": "user", "content": "sí"}],
            "lang": "es",
        },
    )
    text = r.json()["text"] if route == "reply" else r.text
    assert (ran, text) == (["move_file"], "Moví a.txt a Documents.")
    # its own voice is recognized by what was really said; the log stays English
    assert "Moví a.txt a Documents." in said
    assert logged[0][3] == "Moved a.txt to Documents."


def test_without_a_language_everything_stays_english(client):
    _pending("t")
    body = {
        "conversation_id": "t",
        "messages": [{"role": "user", "content": "cancela"}],
    }
    assert client.post("/v1/ultron/reply", json=body).json()["text"] == (
        "Okay, cancelled."
    )
    tools = client.get("/v1/ultron/tools").json()
    assert tools and not any("label" in t for t in tools)


def test_the_tool_menu_and_the_log_are_shown_in_spanish(client, monkeypatch):
    menu = {t["name"]: t for t in client.get("/v1/ultron/tools?lang=es").json()}
    assert menu["check_email"]["label"] == "Revisar correo"
    row = {"ts": 1, "channel": "voice", "tool": "lock_pc", "args": "{}"}
    monkeypatch.setattr(
        ultron_brain, "recent_actions", lambda n: [{**row, "result": "PC locked."}]
    )
    got = client.get("/v1/ultron/actions?lang=es").json()["actions"][0]
    assert (got["label"], got["result"]) == ("Bloquear PC", "PC bloqueado.")
    assert "label" not in client.get("/v1/ultron/actions").json()["actions"][0]
