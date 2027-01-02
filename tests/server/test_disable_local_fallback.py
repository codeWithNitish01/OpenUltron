"""Cloud chat can opt out of contacting Ollama."""

import httpx
import pytest

from ultron.server import ultron_brain as brain


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("cooldown", [True, False])
def test_no_local_fallback(monkeypatch, stream, cooldown):
    monkeypatch.setenv("ULTRON_DISABLE_LOCAL_FALLBACK", "true")
    monkeypatch.setattr(brain, "_skip_dead_omniroute", lambda *_: cooldown)
    monkeypatch.setattr(brain, "_spare_model", lambda *_: None)
    monkeypatch.setattr(
        brain, "_endpoint", lambda _: ("https://example.org", {}, "test")
    )

    def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")

    def unexpected(*args):
        pytest.fail("local inference attempted")

    monkeypatch.setattr(httpx, "post", offline)
    monkeypatch.setattr(httpx, "stream", offline)
    monkeypatch.setattr(brain, "_local", unexpected)
    monkeypatch.setattr(brain, "_local_stream", unexpected)
    with pytest.raises(brain._NoBrain):
        if stream:
            list(brain._chat_stream([], waits=()))
        else:
            brain._chat([], False)


def test_status_skips_ollama(monkeypatch):
    monkeypatch.setenv("ULTRON_DISABLE_LOCAL_FALLBACK", "1")
    monkeypatch.setattr(brain, "_uses_direct_cloud_router_for_brain", lambda: True)
    monkeypatch.setattr(brain, "ollama_models", lambda _: pytest.fail("Ollama probed"))
    assert brain.route_state()["local"] == []
