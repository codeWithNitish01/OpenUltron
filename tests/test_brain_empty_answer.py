"""A model that ends with no text (it spent every token "thinking") is a failure the
next one takes over, and NVIDIA/OpenRouter get reasoning_effort so that's rare."""

from __future__ import annotations

import json

import httpx
import pytest

b = pytest.importorskip("ultron.server.ultron_brain")

NVIDIA = "https://integrate.api.nvidia.com/v1/chat/completions"
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"


@pytest.mark.parametrize(
    "url", [NVIDIA, OPENROUTER, f"{b.OMNIROUTE}/v1/chat/completions"]
)
def test_thinking_off_reaches_services_that_take_it(url):
    assert b._tune({"reasoning_effort": "none"}, url)["reasoning_effort"] == "none"


@pytest.mark.parametrize("url", [GEMINI, "https://api.openai.com/v1/chat/completions"])
def test_others_dont_get_it(url):
    assert "reasoning_effort" not in b._tune({"reasoning_effort": "none"}, url)


@pytest.fixture
def fake_provider_chain(monkeypatch):
    """Two cloud services and the local model; each answer is scripted per URL."""
    monkeypatch.setattr(
        b, "_endpoints", lambda model: [(NVIDIA, {}, "nemo"), (GEMINI, {}, "gem")]
    )
    monkeypatch.setattr(b._providers, "mark_down", lambda key: None)
    monkeypatch.setattr(b._providers, "mark_up", lambda key: None)
    monkeypatch.setattr(b, "_tools", lambda own_browser=True: [])
    monkeypatch.setattr(
        b, "_local", lambda m: {"role": "assistant", "content": "local"}
    )

    def fake_local_stream(messages):
        yield "local"
        return {"role": "assistant", "content": "local"}

    monkeypatch.setattr(b, "_local_stream", fake_local_stream)
    return {}


def _message(content, calls=None):
    return {"choices": [{"message": {"content": content, "tool_calls": calls}}]}


def test_chat_moves_on_after_an_empty_answer(fake_provider_chain, monkeypatch):
    answers = {NVIDIA: _message(None), GEMINI: _message("hello")}
    monkeypatch.setattr(
        b.httpx,
        "post",
        lambda url, **kw: httpx.Response(
            200, json=answers[url], request=httpx.Request("POST", url)
        ),
    )
    assert (
        b._chat([{"role": "user", "content": "x"}], tools=False)["content"] == "hello"
    )
    answers[GEMINI] = _message("  ")
    assert (
        b._chat([{"role": "user", "content": "x"}], tools=False)["content"] == "local"
    )


def test_a_tool_call_without_text_is_an_answer(fake_provider_chain, monkeypatch):
    call = [
        {"id": "1", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    ]
    monkeypatch.setattr(
        b.httpx,
        "post",
        lambda url, **kw: httpx.Response(
            200, json=_message(None, call), request=httpx.Request("POST", url)
        ),
    )
    assert b._chat([{"role": "user", "content": "x"}], tools=True)["tool_calls"] == call


class FakeStream:
    """httpx.stream's response: server-sent lines from one service."""

    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        yield from self.lines


def _sse(*deltas):
    return [
        "data: " + json.dumps({"model": "m", "choices": [{"delta": d}]}) for d in deltas
    ] + ["data: [DONE]"]


def test_stream_moves_on_after_an_empty_answer(fake_provider_chain, monkeypatch):
    streams = {
        # NVIDIA thinking only, then out of tokens: no text at all
        NVIDIA: _sse({"reasoning_content": "Let me think..."}, {}),
        GEMINI: _sse({"content": "Yao Yaoyao is "}, {"content": "an NPC."}),
    }
    monkeypatch.setattr(
        b.httpx, "stream", lambda method, url, **kw: FakeStream(streams[url])
    )
    out = list(b._chat_stream([{"role": "user", "content": "x"}], model=b.CLOUD_MODEL))
    assert "".join(out) == "Yao Yaoyao is an NPC."


def test_stream_with_nothing_anywhere_uses_the_local_model(
    fake_provider_chain, monkeypatch
):
    monkeypatch.setattr(
        b.httpx, "stream", lambda method, url, **kw: FakeStream(_sse({}))
    )
    out = list(b._chat_stream([{"role": "user", "content": "x"}], model=b.CLOUD_MODEL))
    assert out == ["local"]
