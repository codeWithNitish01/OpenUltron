"""ULTRON_PROVIDER sends the voice brain straight to a provider instead of OmniRoute."""

from ultron.server import ultron_brain as b


def test_default_is_omniroute(monkeypatch):
    monkeypatch.delenv("ULTRON_PROVIDER", raising=False)
    url, headers, model = b._endpoint(b.CLOUD_MODEL)
    assert url == f"{b.OMNIROUTE}/v1/chat/completions"
    assert headers == {} and model == b.CLOUD_MODEL


def test_each_provider_gets_its_url_key_and_model(monkeypatch):
    for name, (base, key_name, default) in b.PROVIDERS.items():
        if name == "custom":
            continue
        monkeypatch.setenv("ULTRON_PROVIDER", name.upper())
        monkeypatch.setenv(key_name, "test-key")
        url, headers, model = b._endpoint(b.CLOUD_MODEL)
        assert url == f"{base}/chat/completions"
        assert headers == {"Authorization": "Bearer test-key"}
        assert model == default
        assert b._endpoint("my-model")[2] == "my-model"  # ULTRON_BRAIN_MODEL wins


def test_custom_provider_uses_its_base(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "custom")
    monkeypatch.setenv("ULTRON_API_BASE", "https://llm.example/v1/")
    monkeypatch.setenv("ULTRON_API_KEY", "k")
    assert b._endpoint("m")[0] == "https://llm.example/v1/chat/completions"


def test_nvidia_endpoint_maps_omniroute_alias_and_prefix(monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    # (a) "ultron-free" maps to provider default even when CLOUD_MODEL is overridden.
    monkeypatch.setattr(b, "CLOUD_MODEL", "custom-combo")
    assert b._endpoint("ultron-free")[2] == b.PROVIDERS["nvidia"][2]
    # (b) 2+ slash OmniRoute-prefixed NIM id drops leading "nvidia/".
    assert b._endpoint("nvidia/qwen/qwen4-35b-a3b")[2] == "qwen/qwen4-35b-a3b"
    # (c) 1-slash NVIDIA id stays unchanged.
    assert (
        b._endpoint("nvidia/nemotron-3.5-lightning-30b-a3b")[2]
        == "nvidia/nemotron-3.5-lightning-30b-a3b"
    )
    # (d) With ULTRON_PROVIDER unset (OmniRoute), pass model through untouched.
    monkeypatch.delenv("ULTRON_PROVIDER", raising=False)
    assert b._endpoint("ultron-free")[2] == "ultron-free"
    assert b._endpoint("nvidia/qwen/qwen4-35b-a3b")[2] == "nvidia/qwen/qwen4-35b-a3b"
    # (e) Another provider (openrouter) does NOT strip leading "nvidia/".
    monkeypatch.setenv("ULTRON_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    assert b._endpoint("nvidia/x/y")[2] == "nvidia/x/y"


def test_paid_providers_that_refuse_a_temperature_never_get_one(monkeypatch):
    sent = {}

    def fake_stream(method, url, **kw):
        sent.update(kw["json"])
        raise b.httpx.ConnectError("stop here")

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    monkeypatch.setattr(b, "_local", lambda *a, **k: {"content": ""}, raising=False)
    for name, key in (("openai", "OPENAI_API_KEY"), ("claude", "ANTHROPIC_API_KEY")):
        sent.clear()
        monkeypatch.setenv("ULTRON_PROVIDER", name)
        monkeypatch.setenv(key, "test-key")
        try:
            list(b._chat_stream([{"role": "user", "content": "hi"}], own_browser=False))
        except b.httpx.ConnectError:
            pass
        assert sent["model"] and "temperature" not in sent


def test_gemini_stream_preserves_signature_on_the_right_tool_call(monkeypatch):
    import json

    import pytest

    extra = {"google": {"thought_signature": "opaque-test-signature"}}
    parts = [
        {"index": 0, "id": "a", "function": {"name": "get_weather", "arguments": "{"}},
        {"index": 1, "id": "b", "function": {"name": "get_weather", "arguments": "{}"}},
        {"index": 0, "extra_content": extra},
        {"index": 0, "function": {"arguments": "}"}},
    ]
    lines = [
        "data: " + json.dumps({"choices": [{"delta": {"tool_calls": [part]}}]})
        for part in parts
    ]
    monkeypatch.setenv("ULTRON_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    with b.httpx.Client(
        transport=b.httpx.MockTransport(
            lambda request: b.httpx.Response(200, text="\n".join(lines))
        )
    ) as client:
        monkeypatch.setattr(b.httpx, "stream", client.stream)
        with pytest.raises(StopIteration) as end:
            next(b._chat_stream([{"role": "user", "content": "Weather?"}]))
    first, second = end.value.value["tool_calls"]
    assert first["extra_content"] == extra
    assert first["function"]["arguments"] == "{}"
    assert "extra_content" not in second


def test_gemini_helium_gets_little_thinking_and_room_to_answer(monkeypatch):
    sent = {}

    def fake_call(*args, **kw):
        sent.update(kw["json"])
        raise b.httpx.ConnectError("stop here")

    def local_stream(messages):
        yield ""
        return {"content": ""}

    monkeypatch.setattr(b.httpx, "stream", fake_call)
    monkeypatch.setattr(b.httpx, "post", fake_call)
    monkeypatch.setattr(b, "_local", lambda *a, **k: {"content": ""})
    monkeypatch.setattr(b, "_local_stream", local_stream)
    monkeypatch.setenv("ULTRON_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    messages = [{"role": "user", "content": "hi"}]

    def stream():
        list(b._chat_stream(messages, own_browser=False))

    for call in (stream, lambda: b._chat(messages, tools=False)):
        for env, effort in ((None, "low"), ("none", "minimal"), ("high", "high")):
            sent.clear()
            if env is None:
                monkeypatch.delenv("ULTRON_BRAIN_EFFORT", raising=False)
            else:
                monkeypatch.setenv("ULTRON_BRAIN_EFFORT", env)
            call()
            assert sent["model"] == "gemini-helium"
            assert sent["reasoning_effort"] == effort
            assert sent["max_tokens"] == 32_768
            assert "temperature" not in sent
