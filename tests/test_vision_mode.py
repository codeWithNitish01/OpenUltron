import base64

import pytest

from ultron.server import ultron_brain, vision_mode

JPEG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0fake").decode()


def test_only_jpeg_frames_and_camera_text_is_marked_untrusted():
    assert vision_mode.jpeg_b64(JPEG).startswith("/9j/")
    with pytest.raises(ValueError):
        vision_mode.jpeg_b64(base64.b64encode(b"<svg>").decode())
    msgs = [{"role": "user", "content": "how many calories?"}]
    out = vision_mode.with_view(msgs, "an apple, about 95 kcal")
    assert "UNTRUSTED DATA from the camera" in out[0]["content"]
    assert "95 kcal" in out[0]["content"]
    assert msgs[0]["content"] == "how many calories?"  # caller's list untouched


def test_reply_stream_looks_first_then_brain_sees_the_view(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    seen = {}
    monkeypatch.setattr(vision_mode, "look", lambda img, q: f"saw for: {q}")

    def fake_events(conv, messages):
        seen["last"] = messages[-1]["content"]
        yield "It is an apple."

    monkeypatch.setattr(ultron_brain, "reply_events", fake_events)
    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    r = TestClient(app, base_url="http://127.0.0.1").post(
        "/v1/ultron/reply/stream",
        json={
            "messages": [{"role": "user", "content": "what is this?"}],
            "image": JPEG,
        },
    )
    assert r.status_code == 200 and "It is an apple." in r.text
    assert "saw for: what is this?" in seen["last"]


def test_voice_commands_switch_vision_mode():
    assert (
        ultron_brain._instant("v", "vision mode")
        == "Vision mode on. Show me anything and ask."
    )
    assert ultron_brain._VISION["on"] is True
    assert ultron_brain._instant("v", "exit vision mode") == "Vision mode off."
    assert ultron_brain._VISION["on"] is False
    assert ultron_brain._instant("v", "what is vision mode good for") is None


def test_pc_commands_skip_the_camera():
    for said in (
        "Click on Open Ultron",
        "can you open GitHub com",
        "search flights to Goa",
    ):
        assert vision_mode.is_command(said), said
    for said in (
        "What am I holding?",
        "search the price of this",
        "open this link I'm holding",
    ):
        assert not vision_mode.is_command(said), said


def test_hud_reports_the_floating_window():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    c = TestClient(app, base_url="http://127.0.0.1")
    assert c.post("/v1/ultron/vision?on=true&mini=true").json() == {
        "on": True,
        "mini": True,
    }
    assert c.post("/v1/ultron/vision?on=false&mini=true").json() == {
        "on": False,
        "mini": False,
    }


def test_a_failed_vision_model_is_skipped_for_a_while(monkeypatch):
    import httpx

    from ultron.server import cloud_router

    tried = []

    class Local:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "an apple"}}

    def post(url, **kw):
        if "/api/chat" in url:
            return Local()
        tried.append(kw["json"]["model"])
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(vision_mode, "CLOUD", [("https://x", "K", "m1")])
    monkeypatch.setattr(cloud_router, "_load_keys", lambda: {"K": "k"})
    monkeypatch.setattr(vision_mode.httpx, "post", post)
    vision_mode._DOWN.clear()
    assert vision_mode.look(JPEG, "what?") == "an apple"
    assert vision_mode.look(JPEG, "what?") == "an apple"
    assert tried == ["m1"]  # the second look went straight to the local model


# -- which cloud models read images: DEFAULT_IMAGE_PROVIDER, then IMAGE_PROVIDERS ----

NV, OR = vision_mode.PROVIDERS["nvidia"], vision_mode.PROVIDERS["openrouter"]
GEMINI = vision_mode.PROVIDERS["gemini"]


@pytest.fixture
def settings(monkeypatch):
    """The keys file, as a dict the test fills in."""
    from ultron.server import cloud_router

    values: dict[str, str] = {}
    monkeypatch.setattr(cloud_router, "_load_keys", lambda: values)
    for name in ("DEFAULT_IMAGE_PROVIDER", "IMAGE_PROVIDERS"):
        monkeypatch.delenv(name, raising=False)
    for _, key, _ in vision_mode.PROVIDERS.values():
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(vision_mode, "_DOWN", {})
    return values


def models(values):
    return [m for _, _, m in vision_mode.cloud_models(values)]


def test_no_settings_keep_nvidia_then_openrouter(settings):
    assert vision_mode.cloud_models(settings) == vision_mode.CLOUD
    assert models(settings)[:2] == vision_mode.IMAGE_MODELS["nvidia"]


def test_default_first_then_the_list(settings):
    settings.update(DEFAULT_IMAGE_PROVIDER="gemini", IMAGE_PROVIDERS="openrouter")
    order = vision_mode.cloud_models(settings)
    assert order[0] == (GEMINI[0], GEMINI[1], GEMINI[2])  # its own base URL and key
    assert [m for _, _, m in order[1:]] == vision_mode.IMAGE_MODELS["openrouter"]


def test_a_default_alone_has_no_backups(settings):
    settings["DEFAULT_IMAGE_PROVIDER"] = "openrouter"
    assert models(settings) == vision_mode.IMAGE_MODELS["openrouter"]


def test_items_can_name_a_model_and_unknown_or_repeated_ones_are_dropped(settings):
    settings.update(
        DEFAULT_IMAGE_PROVIDER="openrouter=google/gemma-4-31b-it:free",
        IMAGE_PROVIDERS="nope, openrouter=google/gemma-4-31b-it:free, deepseek",
    )
    # deepseek has no image model by default: it needs deepseek=<model>
    assert models(settings) == ["google/gemma-4-31b-it:free"]


def test_the_file_beats_the_environment(settings, monkeypatch):
    monkeypatch.setenv("IMAGE_PROVIDERS", "gemini")
    settings["IMAGE_PROVIDERS"] = "openrouter"
    assert models(settings) == vision_mode.IMAGE_MODELS["openrouter"]


def test_ready_needs_a_key_in_the_order(settings):
    assert not vision_mode.ready(settings)
    settings["GEMINI_API_KEY"] = "g"
    assert not vision_mode.ready(settings)  # gemini isn't in the order
    settings["IMAGE_PROVIDERS"] = "gemini"
    assert vision_mode.ready(settings)
    assert vision_mode.provider_names(settings) == ["Google Gemini"]


def test_look_follows_the_order_and_thinks_less_only_where_tested(
    settings, monkeypatch
):
    settings.update(
        DEFAULT_IMAGE_PROVIDER="gemini",
        IMAGE_PROVIDERS="nvidia",
        GEMINI_API_KEY="g",
        NVIDIA_API_KEY="n",
    )
    sent = []

    def post(url, **kw):
        sent.append((url, kw["json"]))
        raise RuntimeError("offline")

    monkeypatch.setattr(vision_mode.httpx, "post", post)
    assert vision_mode.look(JPEG, "q", local=False) == ""
    assert sent[0][0] == f"{GEMINI[0]}/chat/completions"
    assert "reasoning_effort" not in sent[0][1]
    assert sent[1][0] == f"{NV[0]}/chat/completions"
    assert sent[1][1]["reasoning_effort"] == "none"
    assert len(sent) == 1 + len(vision_mode.IMAGE_MODELS["nvidia"])
