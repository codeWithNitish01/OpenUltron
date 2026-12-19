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


def _direct_env(monkeypatch, provider: str, key_name: str) -> None:
    monkeypatch.setenv("ULTRON_PROVIDER", provider)
    monkeypatch.setenv(key_name, "test-key")
    monkeypatch.delenv("ULTRON_API_BASE", raising=False)
    monkeypatch.delenv("ULTRON_BRAIN_MODEL", raising=False)


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class _StreamResp:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        yield 'data: {"model": "m", "choices": [{"delta": {"content": "ok"}}]}'
        yield "data: [DONE]"


def test_chat_keeps_reasoning_effort_for_nvidia(monkeypatch):
    _direct_env(monkeypatch, "nvidia", "NVIDIA_API_KEY")
    seen = {}

    def fake_post(url, json, headers, timeout):
        seen["url"] = url
        seen["body"] = json
        return _Resp({"model": "m", "choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(b.httpx, "post", fake_post)
    out = b._chat([{"role": "user", "content": "hi"}], tools=False)
    assert out["content"] == "ok"
    assert seen["url"].startswith("https://integrate.api.nvidia.com/")
    assert seen["body"]["reasoning_effort"] == "none"


def test_chat_omits_reasoning_effort_for_other_direct_providers(monkeypatch):
    _direct_env(monkeypatch, "gemini", "GEMINI_API_KEY")
    seen = {}

    def fake_post(url, json, headers, timeout):
        seen["body"] = json
        return _Resp({"model": "m", "choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(b.httpx, "post", fake_post)
    b._chat([{"role": "user", "content": "hi"}], tools=False)
    assert "reasoning_effort" not in seen["body"]


def test_chat_stream_keeps_reasoning_effort_for_nvidia(monkeypatch):
    _direct_env(monkeypatch, "nvidia", "NVIDIA_API_KEY")
    seen = {}

    def fake_stream(method, url, **kwargs):
        seen["body"] = kwargs["json"]
        return _StreamResp()

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    gen = b._chat_stream([{"role": "user", "content": "hi"}], own_browser=False)
    chunks = []
    try:
        while True:
            chunks.append(next(gen))
    except StopIteration as stop:
        final = stop.value
    assert chunks == ["ok"]
    assert final["content"] == "ok"
    assert seen["body"]["reasoning_effort"] == "none"


def test_direct_provider_model_maps_combo_alias(monkeypatch):
    from ultron.server import routes

    monkeypatch.setenv("ULTRON_PROVIDER", "nvidia")
    monkeypatch.delenv("ULTRON_BRAIN_MODEL", raising=False)
    for alias in ("", "default", "ultron-free", b.CLOUD_MODEL):
        assert routes._direct_provider_model(alias) == b.PROVIDERS["nvidia"][2]
    assert routes._direct_provider_model("nvidia/other") == "nvidia/other"

    monkeypatch.setenv("ULTRON_BRAIN_MODEL", "nvidia/custom")
    assert routes._direct_provider_model("ultron-free") == "nvidia/custom"

    monkeypatch.delenv("ULTRON_PROVIDER", raising=False)
    assert routes._direct_provider_model("ultron-free") == "ultron-free"
