import time

import pytest

from ultron.server import assistant_tools, ultron_brain, ultron_safety
from ultron.server import conversation_memory as cm


def test_finished_session_becomes_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "u.db")
    monkeypatch.setenv("ULTRON_CONVERSATION_MEMORY", "1")
    cm.record("I am porting a game to Roblox")

    def chat(messages, tools):
        return {"content": "User is porting a game to Roblox."}

    cm.summarize_finished(chat)  # still the same session
    assert cm.context() == ""

    later = time.time() + cm.SESSION_GAP + 1
    monkeypatch.setattr(cm.time, "time", lambda: later)
    cm.summarize_finished(chat)
    assert "porting a game" in cm.context()
    assert cm.forget("Roblox") == 1
    assert cm.context() == ""


def test_switch_off(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "u.db")
    monkeypatch.setenv("ULTRON_CONVERSATION_MEMORY", "0")
    cm.record("hello")
    assert cm.context() == ""


def test_off_unless_switched_on(monkeypatch):
    monkeypatch.delenv("ULTRON_CONVERSATION_MEMORY", raising=False)
    assert not cm.enabled()
    monkeypatch.setenv("ULTRON_CONVERSATION_MEMORY", "1")
    assert cm.enabled()


def test_an_empty_or_failed_summary_keeps_the_turns_and_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "u.db")
    monkeypatch.setenv("ULTRON_CONVERSATION_MEMORY", "1")
    monkeypatch.setattr(cm, "_retry_at", 0.0)
    cm.record("I am learning Turkish")
    later = time.time() + cm.SESSION_GAP + 1
    monkeypatch.setattr(cm.time, "time", lambda: later)

    cm.summarize_finished(lambda messages, tools: {"content": ""})
    assert cm._retry_at == later + 600

    def broken(messages, tools):
        raise RuntimeError("no model")

    monkeypatch.setattr(cm, "_retry_at", 0.0)
    cm.summarize_finished(broken)
    assert cm._retry_at == later + 600
    assert cm.forget("Turkish") == 1  # nothing was summarised, the turn is still there


def test_the_forget_tool_also_clears_conversation_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "u.db")
    monkeypatch.setenv("ULTRON_CONVERSATION_MEMORY", "1")
    cm.record("My boat is called Selin")

    said = "forget what I said about Selin"
    result = assistant_tools.run("forget", {"fact": "Selin"}, said=said)

    assert result == "Forgot 1 thing(s)."


def test_a_failure_while_keeping_a_turn_does_not_break_the_reply(monkeypatch):
    def broken(said):
        raise OSError("disk full")

    monkeypatch.setattr(cm, "record", broken)
    monkeypatch.setattr(cm, "summarize_finished", lambda chat: None)
    monkeypatch.setattr(ultron_brain, "_reply_events", lambda conv, messages: ["Hi."])

    said = [{"role": "user", "content": "hello"}]
    assert list(ultron_brain.reply_events("c", said)) == ["Hi."]


def test_replies_are_never_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "u.db")
    monkeypatch.setenv("ULTRON_CONVERSATION_MEMORY", "1")
    monkeypatch.setattr(cm, "summarize_finished", lambda chat: None)
    monkeypatch.setattr(
        ultron_brain, "_reply_events", lambda conv, messages: ["Your mail says hi."]
    )

    said = [{"role": "user", "content": "read my mail"}]
    list(ultron_brain.reply_events("c", said))

    with cm._db() as con:
        rows = con.execute("SELECT role, text FROM turns").fetchall()
    assert rows == [("user", "read my mail")]


@pytest.mark.parametrize(
    "said", ["remove what I said about Selin", "Selin wali baat bhool jao"]
)
def test_every_forget_word_keeps_the_request_out(said, tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "u.db")
    monkeypatch.setenv("ULTRON_CONVERSATION_MEMORY", "1")
    monkeypatch.setattr(cm, "summarize_finished", lambda chat: None)
    monkeypatch.setattr(ultron_brain, "_reply_events", lambda conv, messages: ["Ok."])

    list(ultron_brain.reply_events("c", [{"role": "user", "content": said}]))

    with cm._db() as con:
        assert con.execute("SELECT text FROM turns").fetchall() == []


def test_the_camera_description_is_not_kept(monkeypatch):
    from ultron.server import ultron_brain, vision_mode

    kept = []
    monkeypatch.setattr(ultron_brain, "_reply_events", lambda conv, messages: iter(()))
    monkeypatch.setattr(
        ultron_brain.conversation_memory, "summarize_finished", lambda chat: None
    )
    monkeypatch.setattr(ultron_brain.conversation_memory, "record", kept.append)
    messages = [{"role": "user", "content": "what is this"}]
    list(ultron_brain.reply_events("c", vision_mode.with_view(messages, "a mug")))
    assert kept == ["what is this"]
