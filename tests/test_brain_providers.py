"""The providers the voice brain asks: DEFAULT_TEXT_PROVIDER (or the older
ULTRON_PROVIDER) instead of OmniRoute, then TEXT_PROVIDERS, then the local model."""

import httpx
import pytest

from ultron.server import providers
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


# -- DEFAULT_TEXT_PROVIDER first, then TEXT_PROVIDERS, then the local model ---------


@pytest.fixture
def chain(monkeypatch):
    """Keys file values, answers per URL, and what was asked, in order."""
    from ultron.server import cloud_router

    values: dict[str, str] = {}
    monkeypatch.setattr(cloud_router, "_load_keys", lambda: values)
    for name in ("ULTRON_PROVIDER", "DEFAULT_TEXT_PROVIDER", "TEXT_PROVIDERS"):
        monkeypatch.delenv(name, raising=False)
    for _, key, _ in b.PROVIDERS.values():
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(providers, "_down", {})
    state = {"values": values, "ok": set(), "asked": []}

    def post(url, json=None, headers=None, timeout=None):
        state["asked"].append((url, json["model"]))
        if url not in state["ok"]:
            raise httpx.ConnectError("down")
        return httpx.Response(
            200,
            json={"model": json["model"], "choices": [{"message": {"content": "hi"}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(b.httpx, "post", post)
    monkeypatch.setattr(
        b, "_local", lambda m: {"role": "assistant", "content": "local"}
    )
    return state


def url(name):
    return f"{b.PROVIDERS[name][0]}/chat/completions"


def test_new_name_wins_over_the_old_one(chain):
    chain["values"].update(
        ULTRON_PROVIDER="nvidia", DEFAULT_TEXT_PROVIDER="gemini", GEMINI_API_KEY="g"
    )
    assert b._endpoint(b.CLOUD_MODEL)[0] == url("gemini")


def test_chat_falls_through_backups_then_local(chain):
    chain["values"].update(
        DEFAULT_TEXT_PROVIDER="nvidia",
        TEXT_PROVIDERS="gemini, openrouter=some/model:free",
        NVIDIA_API_KEY="n",
        GEMINI_API_KEY="g",
        OPENROUTER_API_KEY="o",
    )
    chain["ok"].add(url("openrouter"))
    assert b._chat([{"role": "user", "content": "x"}], tools=False)["content"] == "hi"
    assert [u for u, _ in chain["asked"]] == [
        url(n) for n in ("nvidia", "gemini", "openrouter")
    ]
    assert chain["asked"][-1][1] == "some/model:free"
    chain["ok"].clear()
    assert (
        b._chat([{"role": "user", "content": "x"}], tools=False)["content"] == "local"
    )


def test_a_backup_without_a_key_is_skipped(chain):
    chain["values"].update(
        DEFAULT_TEXT_PROVIDER="nvidia", TEXT_PROVIDERS="gemini", NVIDIA_API_KEY="n"
    )
    assert [u for u, _, _ in b._endpoints(b.CLOUD_MODEL)] == [url("nvidia")]


def test_a_failed_provider_is_skipped_for_a_while(chain):
    chain["values"].update(
        DEFAULT_TEXT_PROVIDER="nvidia",
        TEXT_PROVIDERS="gemini",
        NVIDIA_API_KEY="n",
        GEMINI_API_KEY="g",
    )
    chain["ok"].add(url("gemini"))
    b._chat([{"role": "user", "content": "x"}], tools=False)
    chain["asked"].clear()
    b._chat([{"role": "user", "content": "x"}], tools=False)
    assert [u for u, _ in chain["asked"]] == [url("gemini")]  # nvidia skipped now


def test_brain_model_is_only_for_the_default_provider(chain, monkeypatch):
    chain["values"].update(
        DEFAULT_TEXT_PROVIDER="nvidia",
        TEXT_PROVIDERS="gemini",
        NVIDIA_API_KEY="n",
        GEMINI_API_KEY="g",
    )
    got = [m for _, _, m in b._endpoints("my-model")]
    assert got == ["my-model", b.PROVIDERS["nvidia"][2], b.PROVIDERS["gemini"][2]]


def test_stream_moves_on_only_before_anything_was_sent(chain, monkeypatch):
    chain["values"].update(
        DEFAULT_TEXT_PROVIDER="nvidia",
        TEXT_PROVIDERS="gemini",
        NVIDIA_API_KEY="n",
        GEMINI_API_KEY="g",
    )
    monkeypatch.setattr(b, "_tools", lambda own_browser=True: [])
    tried = []

    def once(messages, own_browser, url_, headers, model, effort, sent):
        tried.append(url_)
        if url_ == url("nvidia"):
            raise httpx.ConnectError("down")
        yield "from gemini"
        return {"role": "assistant", "content": "from gemini"}

    monkeypatch.setattr(b, "_stream_once", once)
    out = list(b._chat_stream([{"role": "user", "content": "x"}], model=b.CLOUD_MODEL))
    assert out == ["from gemini"] and tried == [url("nvidia"), url("gemini")]

    def half(messages, own_browser, url_, headers, model, effort, sent):
        sent.append(True)
        yield "par"
        raise httpx.ReadTimeout("stalled")

    monkeypatch.setattr(b, "_stream_once", half)
    providers._down.clear()
    with pytest.raises(httpx.ReadTimeout):  # half an answer: no other model takes over
        list(b._chat_stream([{"role": "user", "content": "x"}], model=b.CLOUD_MODEL))


def test_keys_never_reach_the_log(chain, caplog):
    chain["values"].update(
        DEFAULT_TEXT_PROVIDER="nvidia",
        TEXT_PROVIDERS="gemini",
        NVIDIA_API_KEY="secret-nv-123",
        GEMINI_API_KEY="secret-gm-456",
    )
    b._chat([{"role": "user", "content": "x"}], tools=False)
    assert "secret-" not in caplog.text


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
