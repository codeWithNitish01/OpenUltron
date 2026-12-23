"""The offline chat can use another server than Ollama."""

import httpx
import pytest

from ultron.server import ultron_brain as b

URL = "http://127.0.0.1:10100/inference/v1"


@pytest.fixture
def seen(monkeypatch):
    calls = []

    def post(url, **kw):
        calls.append(url)
        reply = {"choices": [{"message": {"content": "hi"}}]}
        return httpx.Response(200, json=reply, request=httpx.Request("POST", url))

    monkeypatch.setattr(b, "LOCAL_CHAT_URL", URL)
    monkeypatch.setattr(b.httpx, "post", post)
    return calls


def test_one_reply(seen):
    assert b._local([{"role": "user", "content": "hey"}])["content"] == "hi"
    assert seen == [f"{URL}/chat/completions"]


def test_the_streamed_reply_comes_in_one_piece(seen):
    assert list(b._local_stream([])) == ["hi"]
    assert seen == [f"{URL}/chat/completions"]
