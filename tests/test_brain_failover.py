"""ULTRON_PROVIDER=a,b,c: the brain tries providers in order and skips failed ones."""

import json

import httpx
import pytest

from ultron.server import provider_chain
from ultron.server import ultron_brain as b


@pytest.fixture(autouse=True)
def _providers(monkeypatch):
    provider_chain.reset()
    monkeypatch.setenv("ULTRON_PROVIDER", "claude,gemini,nvidia")
    for key in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.setenv(key, "k-" + key)
    monkeypatch.setattr(b, "_tools", lambda *a, **k: [])
    monkeypatch.setattr(
        b, "_local", lambda m, *a: {"role": "assistant", "content": "local"}
    )
    yield
    provider_chain.reset()


def _status(code, text="", headers=None):
    req = httpx.Request("POST", "https://x.test/chat/completions")
    return httpx.Response(code, text=text, headers=headers or {}, request=req)


def _answer(text):
    return httpx.Response(
        200,
        json={
            "model": "m",
            "choices": [{"message": {"role": "assistant", "content": text}}],
        },
        request=httpx.Request("POST", "https://x.test"),
    )


def test_targets_follow_the_order_and_skip_a_provider_without_a_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setattr("ultron.server.cloud_router._load_keys", lambda: {})
    assert [t.provider for t in b._targets(b.CLOUD_MODEL)] == ["claude", "nvidia"]


def test_one_provider_or_none_is_exactly_what_it_was(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "gemini")
    (only,) = b._targets(b.CLOUD_MODEL)
    assert (only.url, only.model) == (
        b._endpoint(b.CLOUD_MODEL)[0],
        b.PROVIDERS["gemini"][2],
    )
    monkeypatch.delenv("ULTRON_PROVIDER")
    (router,) = b._targets(b.CLOUD_MODEL)
    assert router.provider == "router" and router.headers == {}


@pytest.mark.parametrize(
    ("status", "text", "blocks_provider"),
    [
        (401, "", True),  # bad key: the whole provider
        (429, "daily limit reached", True),  # quota: the whole provider
        (404, "", False),  # a missing model: only that model
        (503, "", False),  # a server error: only that model, briefly
    ],
)
def test_a_failure_moves_on_to_the_next_provider(
    monkeypatch, status, text, blocks_provider
):
    calls = []

    def post(url, json=None, headers=None, timeout=None):
        calls.append(json["model"])
        return _status(status, text) if len(calls) == 1 else _answer("from second")

    monkeypatch.setattr(b.httpx, "post", post)
    assert (
        b._chat([{"role": "user", "content": "hi"}], False)["content"] == "from second"
    )
    assert len(calls) == 2
    first = b._targets(b.CLOUD_MODEL)[0]
    assert provider_chain._blocked.get(
        first.provider if blocks_provider else f"{first.provider}/{first.model}"
    )


def test_a_blocked_provider_is_not_asked_again(monkeypatch):
    seen = []

    def post(url, json=None, headers=None, timeout=None):
        seen.append(url)
        return _status(401) if "anthropic" in url else _answer("ok")

    monkeypatch.setattr(b.httpx, "post", post)
    b._chat([], False)
    b._chat([], False)
    assert sum("anthropic" in u for u in seen) == 1


def test_when_every_provider_fails_the_local_model_answers(monkeypatch):
    monkeypatch.setattr(b.httpx, "post", lambda *a, **k: _status(500))
    assert b._chat([], False)["content"] == "local"


class _Stream:
    def __init__(self, status, lines):
        self.status_code, self._lines = status, lines

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b""

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "bad",
                request=httpx.Request("POST", "https://x.test"),
                response=_status(self.status_code),
            )

    def iter_lines(self):
        return iter(self._lines)


def _chunk(text):
    return "data: " + json.dumps(
        {"model": "m", "choices": [{"delta": {"content": text}}]}
    )


def test_streaming_moves_on_only_if_nothing_arrived(monkeypatch):
    streams = iter([_Stream(503, []), _Stream(200, [_chunk("hello"), "data: [DONE]"])])
    monkeypatch.setattr(b.httpx, "stream", lambda *a, **k: next(streams))
    out = list(b._chat_stream([], model=b.CLOUD_MODEL))
    assert out == ["hello"]


def test_a_reply_is_never_continued_by_a_second_model(monkeypatch):
    class Broken(_Stream):
        def iter_lines(self):
            yield _chunk("half a sen")
            raise httpx.ReadTimeout("stalled")

    streams = iter([Broken(200, []), _Stream(200, [_chunk("tence"), "data: [DONE]"])])
    monkeypatch.setattr(b.httpx, "stream", lambda *a, **k: next(streams))
    got = []
    with pytest.raises(httpx.ReadTimeout):
        for piece in b._chat_stream([], model=b.CLOUD_MODEL):
            got.append(piece)
    assert got == ["half a sen"]  # the second model never spoke


@pytest.mark.parametrize(
    ("status", "text", "headers", "reason", "blocked"),
    [
        (402, "", {}, "account-quota", "nvidia"),
        (429, "quota exceeded", {}, "account-quota", "nvidia"),
        (429, "slow down", {"retry-after": "7"}, "model-rate-limit", "nvidia/a"),
        (410, "", {}, "model-gone", "nvidia/a"),
        (400, "", {}, "bad-request", None),
        (422, "", {}, "bad-request", None),
        (500, "", {}, "model-error", "nvidia/a"),
    ],
)
def test_each_status_blocks_what_it_applies_to(status, text, headers, reason, blocked):
    response = _status(status, text, headers)
    exc = httpx.HTTPStatusError("x", request=response.request, response=response)
    assert provider_chain.failed("nvidia", "a", exc) == reason
    assert list(provider_chain._blocked) == ([blocked] if blocked else [])


def test_a_second_model_limited_soon_after_blocks_the_provider():
    response = _status(429)
    exc = httpx.HTTPStatusError("x", request=response.request, response=response)
    provider_chain.failed("nvidia", "a", exc)
    assert provider_chain.failed("nvidia", "b", exc) == "provider-rate-limit"
    assert not provider_chain.usable("nvidia", "c")


def test_connection_errors_and_timeouts():
    assert provider_chain.failed("x", "a", httpx.ConnectError("no")) == "network"
    assert provider_chain.failed("y", "a", httpx.ReadTimeout("slow")) == "model-error"
    assert set(provider_chain._blocked) == {"x", "y/a"}


def test_an_unreadable_body_is_not_a_crash():
    def gone():
        raise httpx.StreamClosed()

    req = httpx.Request("POST", "https://x.test")
    response = httpx.Response(429, request=req)
    response.read = gone
    exc = httpx.HTTPStatusError("x", request=req, response=response)
    assert provider_chain.failed("nvidia", "a", exc) == "model-rate-limit"


def test_a_refused_requests_body_is_redacted_in_the_log(caplog):
    response = _status(400, "bad key sk-abcdefghij1234567890abcdefgh")
    exc = httpx.HTTPStatusError("x", request=response.request, response=response)
    provider_chain.failed("nvidia", "a", exc)
    assert "sk-abcdefghij" not in caplog.text


def test_custom_base_and_per_provider_model(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "custom,gemini")
    monkeypatch.setenv(b.PROVIDERS["custom"][1], "k")
    monkeypatch.setenv("ULTRON_API_BASE", "https://my.test/v1/")
    monkeypatch.setenv("ULTRON_GEMINI_MODEL", "my-gemini")
    first, second = b._targets(b.CLOUD_MODEL)
    assert first.url == "https://my.test/v1/chat/completions"
    assert second.model == "my-gemini"


def test_a_router_that_refuses_is_left_alone(monkeypatch):
    monkeypatch.delenv("ULTRON_PROVIDER")
    monkeypatch.setattr(b, "_OMNIROUTE_DOWN_UNTIL", 0.0)
    calls = []

    def post(*a, **k):
        calls.append(1)
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(b.httpx, "post", post)
    assert b._chat([], False)["content"] == "local"
    assert b._chat([], False)["content"] == "local"
    assert len(calls) == 1


def test_streamed_tool_calls_are_joined_and_noise_is_skipped(monkeypatch):
    def part(**delta):
        return "data: " + json.dumps({"model": "m", "choices": [{"delta": delta}]})

    lines = [
        ": comment",
        'data: {"model": "keepalive"}',
        part(tool_calls=[{"index": 0, "id": "1", "function": {"name": "f"}}]),
        part(tool_calls=[{"index": 0, "function": {"arguments": "{}"}}]),
        "data: [DONE]",
    ]
    monkeypatch.setattr(b.httpx, "stream", lambda *a, **k: _Stream(200, lines))
    gen = b._chat_stream([], model=b.CLOUD_MODEL)
    with pytest.raises(StopIteration) as done:
        next(gen)
    assert done.value.value["tool_calls"][0]["function"] == {
        "name": "f",
        "arguments": "{}",
    }


def test_a_non_streamed_request_offers_the_tools(monkeypatch):
    sent = {}

    def post(url, json=None, headers=None, timeout=None):
        sent.update(json)
        return _answer("ok")

    monkeypatch.setattr(b.httpx, "post", post)
    b._chat([], True)
    assert sent["tools"] == []


GOOGLE_HOST = "generativelanguage.googleapis.com"


def _no_local(messages):
    raise httpx.ConnectError("no local model")
    yield  # a generator, like the real one


def _run(**kw):
    return list(b._chat_stream([], model=b.CLOUD_MODEL, **kw))


def test_all_busy_and_no_local_model_asks_them_all_again(monkeypatch):
    asked, slept = [], []

    def stream(method, url, **kw):
        asked.append(url)
        return _Stream(503, [])

    monkeypatch.setattr(b.httpx, "stream", stream)
    monkeypatch.setattr(b, "_local_stream", _no_local)
    monkeypatch.setattr(b.time, "sleep", slept.append)
    with pytest.raises(b._NoBrain, match="overloaded"):
        _run()
    assert len(asked) == 9 and slept == [1, 2]  # cool-downs don't stop the retry


def test_all_cooling_down_and_no_local_model_asks_anyway(monkeypatch):
    for name in ("claude", "gemini", "nvidia"):
        provider_chain._block(name, 3600, "test")
    monkeypatch.setattr(b, "_local_stream", _no_local)
    monkeypatch.setattr(
        b.httpx,
        "stream",
        lambda *a, **k: _Stream(200, [_chunk("back"), "data: [DONE]"]),
    )
    assert _run() == ["back"]


def test_only_google_gets_geminis_signature(monkeypatch):
    signed = {"google": {"thought_signature": "abc"}}
    call = {"id": "1", "type": "function", "extra_content": signed}
    talk = [{"role": "assistant", "tool_calls": [call]}]
    sent = {}

    def stream(method, url, json=None, **kw):
        sent[httpx.URL(url).host] = json["messages"][0]["tool_calls"][0]
        if GOOGLE_HOST in url:
            return _Stream(200, [_chunk("ok"), "data: [DONE]"])
        return _Stream(503, [])

    monkeypatch.setattr(b.httpx, "stream", stream)
    assert list(b._chat_stream(talk, model=b.CLOUD_MODEL)) == ["ok"]
    assert "extra_content" not in sent["api.anthropic.com"]
    assert sent[GOOGLE_HOST]["extra_content"] == signed


def test_a_streamed_quota_answer_blocks_the_whole_provider(monkeypatch):
    def handler(request):
        if request.url.host == "api.anthropic.com":
            return httpx.Response(429, stream=httpx.ByteStream(b"daily limit"))
        return httpx.Response(200, text=_chunk("ok") + "\n\ndata: [DONE]\n")

    def stream(method, url, timeout=None, **kw):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        return client.stream(method, url, **kw)

    monkeypatch.setattr(b.httpx, "stream", stream)
    assert _run() == ["ok"]
    assert "claude" in provider_chain._blocked
