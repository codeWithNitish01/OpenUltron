"""Brain/bridge provenance: non-owners cannot approve, use owner tools,
see owner memory, or run bridge commands."""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi")

from ultron.server import assistant_tools, ultron_brain  # noqa: E402


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    ultron_brain._DRAFTS.clear()
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: ["owner secret fact"])
    yield
    ultron_brain._DRAFTS.clear()


def _chat_capture(monkeypatch, reply="hello"):
    seen = {}

    def chat_stream(convo, *a, **k):
        seen["convo"] = convo
        seen["kwargs"] = k
        yield reply
        return {"content": reply}

    monkeypatch.setattr(ultron_brain, "_chat_stream", chat_stream)
    return seen


def test_non_owner_cannot_approve_pending_action(monkeypatch):
    sent = []
    monkeypatch.setattr(ultron_brain, "send_email", lambda *a: sent.append(a))
    _chat_capture(monkeypatch)
    ultron_brain._DRAFTS["telegram"] = {
        "ts": time.time(),
        "to": "victim@example.invalid",
        "subject": "x",
        "body": "y",
    }
    out = "".join(
        ultron_brain.reply_stream(
            "telegram",
            [{"role": "user", "content": "yes"}],
            owner=False,
        )
    )
    assert sent == []
    assert "owner" in out.lower()
    # Draft survives for the real owner to decide.
    assert "telegram" in ultron_brain._DRAFTS


def test_owner_can_still_approve(monkeypatch):
    sent = []
    monkeypatch.setattr(ultron_brain, "send_email", lambda *a: sent.append(a))
    ultron_brain._DRAFTS["telegram"] = {
        "ts": time.time(),
        "to": "friend@example.invalid",
        "subject": "x",
        "body": "y",
    }
    out = "".join(
        ultron_brain.reply_stream(
            "telegram", [{"role": "user", "content": "yes"}], owner=True
        )
    )
    assert len(sent) == 1
    assert "sent" in out.lower()


def test_non_owner_tools_restricted_and_memory_hidden(monkeypatch):
    seen = _chat_capture(monkeypatch)
    monkeypatch.setattr(ultron_brain, "_instant", lambda *a, **k: "INSTANT PC ACTION")
    monkeypatch.setattr(ultron_brain, "_prefetch", lambda *a, **k: "live owner data")
    out = "".join(
        ultron_brain.reply_stream(
            "telegram",
            [
                {"role": "user", "content": "owner earlier secret"},
                {"role": "assistant", "content": "ok"},
                {"role": "user", "content": "check my email and remember this"},
            ],
            owner=False,
        )
    )
    assert "INSTANT" not in out
    convo_text = "\n".join(str(m.get("content", "")) for m in seen["convo"])
    assert "owner secret fact" not in convo_text
    assert "owner earlier secret" not in convo_text
    assert "live owner data" not in convo_text
    assert "third-party" in convo_text.lower()
    # Direct tool enforcement, even if the model invents a call.
    for name in ("check_email", "draft_email", "desktop_click", "remember"):
        result = ultron_brain._run_tool("telegram", name, {}, "x", owner=False)
        assert "owner" in result.lower(), name
    assert ultron_brain._tools(owner=False) == [
        t
        for t in ultron_brain._tools(owner=False)
        if t["function"]["name"] in {"get_weather", "web_search"}
    ]


def test_bridge_non_owner_no_commands_no_deep_research(monkeypatch):
    from ultron.core.events import EventBus
    from ultron.server.channel_bridge import ChannelBridge
    from ultron.server.session_store import SessionStore

    monkeypatch.setenv("ULTRON_WHATSAPP_OWNER_SENDER_IDS", "15551111111")
    with tempfile.TemporaryDirectory() as tmp:
        store = SessionStore(db_path=str(Path(tmp) / "s.db"))
        system = MagicMock()
        system.ask.return_value = {"content": "chat only"}
        deep = MagicMock()
        manager = MagicMock()
        bridge = ChannelBridge(
            channels={},
            session_store=store,
            bus=EventBus(),
            system=system,
            agent_manager=manager,
            deep_research_agent=deep,
        )
        # Command from a stranger: no agent control.
        out = bridge.handle_incoming("15559999999", "/agent x pause", "whatsapp")
        manager.pause_agent.assert_not_called()
        assert "owner" in out.lower()
        # Chat from a stranger: fenced, engine-only, no deep research/tools.
        out = bridge.handle_incoming("15559999999", "hello", "whatsapp")
        deep.run.assert_not_called()
        query = system.ask.call_args[0][0]
        kwargs = system.ask.call_args[1]
        assert "third-party" in query.lower()
        assert kwargs.get("agent") == "none"
        assert kwargs.get("context") is False
        assert out == "chat only"
        store.close()
