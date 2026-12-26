"""The settings module the window reads and writes through.

Every case states one rule the window depends on: a stored secret never comes
back in the clear, a blank field keeps what was there, and a second save does
not need the same answer typed again.
"""

from __future__ import annotations

import json

import pytest

from ultron import first_run, setup_ui


@pytest.fixture
def keys_env(tmp_path, monkeypatch):
    """A cloud-keys.env of this test's own, with no inherited provider."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("OPENJARVIS_HOME", str(home))
    for name in ("ULTRON_PROVIDER", "OLLAMA_HOST", "ULTRON_API_BASE"):
        monkeypatch.delenv(name, raising=False)
    return home / "cloud-keys.env"


def _write(path, **values: str) -> None:
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")


# -- describe -----------------------------------------------------------------------


def test_describe_offers_every_console_provider(keys_env):
    """Every named provider is offered; the two provider-less answers are one."""
    described = setup_ui.describe()
    assert [p["provider"] for p in described["providers"]] == [
        c.provider for c in first_run.CHOICES if c.provider
    ] + [""]
    assert described["uncheckable"] == ["claude"]


def test_the_one_provider_less_choice_covers_omniroute_and_local_only(keys_env):
    """Both save ULTRON_PROVIDER="", so two entries would be indistinguishable."""
    last = setup_ui.describe()["providers"][-1]
    assert last["provider"] == ""
    assert last["key_name"] == ""
    assert last["base_url"] == ""
    assert "Ollama" in last["label"]


def test_describe_masks_a_stored_key_and_says_it_is_set(keys_env):
    _write(keys_env, NVIDIA_API_KEY="nvapi-0123456789abcdefghij")
    described = setup_ui.describe()
    assert described["key_set"]["NVIDIA_API_KEY"] is True
    assert described["keys"]["NVIDIA_API_KEY"] == "...ghij"
    assert "nvapi-0123456789abcdefghij" not in json.dumps(described)


def test_a_short_key_is_not_partly_shown(keys_env):
    _write(keys_env, NVIDIA_API_KEY="nvapi-short")
    assert setup_ui.describe()["keys"]["NVIDIA_API_KEY"] == "********"


def test_describe_reports_the_values_the_window_fills_in(keys_env):
    _write(
        keys_env,
        ULTRON_PROVIDER="glm",
        ULTRON_BRAIN_MODEL="glm-5.3-flash",
        ULTRON_CREATOR="Sam",
        OLLAMA_HOST="",
    )
    described = setup_ui.describe()
    assert described["current"]["ULTRON_PROVIDER"] == "glm"
    assert described["current"]["ULTRON_BRAIN_MODEL"] == "glm-5.3-flash"
    assert described["current"]["ULTRON_CREATOR"] == "Sam"
    assert described["defaults"]["local_model"] == first_run.DEFAULT_LOCAL_MODEL


def test_every_provider_carries_what_the_window_shows_for_it(keys_env):
    by_name = {p["provider"]: p for p in setup_ui.describe()["providers"]}
    assert by_name["nvidia"]["base_url"] == "https://integrate.api.nvidia.com/v1"
    assert by_name["nvidia"]["key_name"] == "NVIDIA_API_KEY"
    assert by_name["nvidia"]["check"] is True
    assert by_name["claude"]["check"] is False
    # The custom choice has no address of its own: the user types one.
    assert by_name["custom"]["base_url"] == ""


# -- models and check ---------------------------------------------------------------


def _listing(monkeypatch, ids):
    def fake_get(url, headers=None, timeout=None):
        fake_get.seen = (url, headers)

        class Reply:
            is_success = True

            def json(self):
                return {"data": [{"id": i} for i in ids]}

        return Reply()

    fake_get.seen = None
    monkeypatch.setattr("httpx.get", fake_get)
    return fake_get


def test_models_are_what_the_provider_lists_for_the_key(monkeypatch, keys_env):
    seen = _listing(monkeypatch, ["a/b", "c/d"])
    result = setup_ui.models("nvidia", "", "k")
    assert result == {
        "models": ["a/b", "c/d"],
        "listed": True,
        "default": "nvidia/nemotron-3.5-lightning-30b-a3b",
        "uncheckable": False,
    }
    url, headers = seen.seen
    assert url == "https://integrate.api.nvidia.com/v1/models"
    assert headers == {"Authorization": "Bearer k"}


def test_a_provider_that_lists_nothing_still_offers_its_default(monkeypatch):
    _listing(monkeypatch, [])
    result = setup_ui.models("nvidia", "", "k")
    assert result["listed"] is False
    assert result["models"] == ["nvidia/nemotron-3.5-lightning-30b-a3b"]


def test_no_key_means_no_request_and_the_default(monkeypatch):
    monkeypatch.setattr(
        "httpx.get", lambda *a, **k: pytest.fail("asked the provider without a key")
    )
    assert setup_ui.models("nvidia", "", "")["models"] == [
        "nvidia/nemotron-3.5-lightning-30b-a3b"
    ]


def test_an_unreachable_provider_does_not_break_the_window(monkeypatch):
    def explode(*a, **k):
        raise OSError("the network is down")

    monkeypatch.setattr("httpx.get", explode)
    result = setup_ui.models("glm", "", "k")
    assert result["listed"] is False
    assert result["models"] == ["glm-5.3-flash"]


def test_a_typed_address_beats_the_table(monkeypatch):
    seen = _listing(monkeypatch, ["m"])
    setup_ui.models("custom", "http://127.0.0.1:1234/v1", "k")
    assert seen.seen[0] == "http://127.0.0.1:1234/v1/models"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, {"ok": True, "reason": "the key works"}),
        (401, {"ok": False, "reason": "the provider refused this key"}),
    ],
)
def test_check_turns_the_status_into_a_sentence(monkeypatch, status, expected):
    class Reply:
        is_success = status == 200
        status_code = status

    monkeypatch.setattr("httpx.get", lambda *a, **k: Reply())
    assert setup_ui.check("nvidia", "", "k") == expected


def test_check_says_so_when_it_cannot_tell(monkeypatch):
    import httpx

    def refuse(*a, **k):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr("httpx.get", refuse)
    assert setup_ui.check("nvidia", "", "k") == {
        "ok": None,
        "reason": "could not reach the provider",
    }


def test_a_provider_whose_check_needs_another_header_is_not_checked(monkeypatch):
    monkeypatch.setattr(
        "httpx.get", lambda *a, **k: pytest.fail("checked a provider we cannot check")
    )
    assert setup_ui.check("claude", "", "sk-ant")["ok"] is None


# -- ollama -------------------------------------------------------------------------


def test_ollama_reports_the_models_it_found(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_models", lambda url: ["qwen3.5:2b"])
    assert setup_ui.ollama_models("") == {
        "url": "http://localhost:11434",
        "models": ["qwen3.5:2b"],
        "reachable": True,
    }


def test_a_missing_ollama_is_unreachable_not_empty(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_models", lambda url: None)
    result = setup_ui.ollama_models("192.168.1.20:11434")
    assert result == {
        "url": "http://192.168.1.20:11434",
        "models": [],
        "reachable": False,
    }


# -- apply --------------------------------------------------------------------------


def test_apply_writes_the_answers(keys_env):
    result = setup_ui.apply(
        {
            "provider": "nvidia",
            "api_key": "nvapi-key-value",
            "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
            "creator": "Sam",
            "city": "Leeds",
        }
    )
    assert result["warnings"] == []
    written = first_run.read_keys(keys_env)
    assert written["ULTRON_PROVIDER"] == "nvidia"
    assert written["NVIDIA_API_KEY"] == "nvapi-key-value"
    assert written["ULTRON_BRAIN_MODEL"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert written["ULTRON_CREATOR"] == "Sam"
    assert written["ULTRON_HOME_CITY"] == "Leeds"


def test_a_second_save_without_the_key_keeps_the_stored_one(keys_env):
    _write(keys_env, NVIDIA_API_KEY="nvapi-original")
    setup_ui.apply({"provider": "nvidia", "api_key": "", "model": "m"})
    assert first_run.read_keys(keys_env)["NVIDIA_API_KEY"] == "nvapi-original"


def test_an_absent_key_field_also_keeps_the_stored_one(keys_env):
    _write(keys_env, NVIDIA_API_KEY="nvapi-original")
    setup_ui.apply({"provider": "nvidia", "model": "m"})
    assert first_run.read_keys(keys_env)["NVIDIA_API_KEY"] == "nvapi-original"


def test_settings_the_window_does_not_show_survive_a_save(keys_env):
    _write(keys_env, NVIDIA_API_KEY="k", ULTRON_VISION_MODEL="llava", OLLAMA_HOST="")
    setup_ui.apply({"provider": "nvidia", "model": "m"})
    written = first_run.read_keys(keys_env)
    assert written["ULTRON_VISION_MODEL"] == "llava"


def test_choosing_local_only_clears_the_provider(keys_env):
    _write(keys_env, ULTRON_PROVIDER="nvidia")
    setup_ui.apply({"provider": "", "model": "qwen3.5:2b"})
    assert first_run.read_keys(keys_env)["ULTRON_PROVIDER"] == ""


def test_an_unknown_provider_is_refused_and_writes_nothing(keys_env):
    with pytest.raises(ValueError, match="Unknown ULTRON_PROVIDER 'nope'"):
        setup_ui.apply({"provider": "nope"})
    assert not keys_env.exists()


def test_a_providers_own_address_is_not_pinned(keys_env):
    """Pinning it would freeze an old URL after the brain's table moves on."""
    setup_ui.apply(
        {"provider": "nvidia", "api_base": "https://integrate.api.nvidia.com/v1"}
    )
    assert first_run.read_keys(keys_env)["ULTRON_API_BASE"] == ""


def test_a_typed_address_is_kept(keys_env):
    setup_ui.apply({"provider": "custom", "api_base": "http://127.0.0.1:1234/v1"})
    assert (
        first_run.read_keys(keys_env)["ULTRON_API_BASE"] == "http://127.0.0.1:1234/v1"
    )


def test_custom_without_an_address_is_saved_with_a_warning(keys_env):
    result = setup_ui.apply({"provider": "custom", "api_key": "k"})
    assert any("API address" in w for w in result["warnings"])


def test_a_choice_with_no_key_says_the_key_went_nowhere(keys_env):
    result = setup_ui.apply({"provider": "", "api_key": "typed-by-mistake"})
    assert any("no key to store" in w for w in result["warnings"])
    assert "typed-by-mistake" not in keys_env.read_text(encoding="utf-8")


def test_check_model_warns_about_a_name_the_provider_does_not_list(
    monkeypatch, keys_env
):
    monkeypatch.setattr(setup_ui, "cloud_models", lambda base, key: ["only/this"])
    _write(keys_env, NVIDIA_API_KEY="k")
    result = setup_ui.apply(
        {"provider": "nvidia", "model": "not/listed"}, check_model=True
    )
    assert any("does not list 'not/listed'" in w for w in result["warnings"])


def test_check_model_is_quiet_about_a_name_it_cannot_see(monkeypatch, keys_env):
    monkeypatch.setattr(setup_ui, "cloud_models", lambda base, key: [])
    _write(keys_env, NVIDIA_API_KEY="k")
    result = setup_ui.apply(
        {"provider": "nvidia", "model": "not/listed"}, check_model=True
    )
    assert result["warnings"] == []


def test_the_key_is_never_written_into_the_comment_header(keys_env):
    setup_ui.apply({"provider": "nvidia", "api_key": "nvapi-secret"})
    body = keys_env.read_text(encoding="utf-8")
    assert body.count("nvapi-secret") == 1


# -- the bundled skill --------------------------------------------------------------


def test_the_browser_skill_ships_with_ultron():
    names = [s["name"] for s in setup_ui.bundled_skills()]
    assert names == ["browseros-neo"]


def test_installing_a_bundled_skill_writes_a_loadable_skill(tmp_path, monkeypatch):
    target = tmp_path / "skills"
    monkeypatch.setattr(
        "ultron.skills.importer.SkillImporter.__init__",
        _importer_init_to(target),
    )
    result = setup_ui.install_skill("browseros-neo")
    assert result["installed"] is True
    assert result["warnings"] == []
    assert (target / "bundled" / "browseros-neo" / "SKILL.md").exists()


def _importer_init_to(target):
    from ultron.skills.importer import SkillImporter

    original = SkillImporter.__init__

    def init(self, *args, **kwargs):
        kwargs["target_root"] = target
        original(self, *args, **kwargs)

    return init


def test_installing_an_unknown_skill_is_refused(tmp_path):
    with pytest.raises(ValueError, match="No bundled skill called 'nope'"):
        setup_ui.install_skill("nope")


# -- the command line ---------------------------------------------------------------


def run_cli(*argv: str) -> tuple[int, dict]:
    import io
    from contextlib import redirect_stdout

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = setup_ui.main(list(argv))
    return code, json.loads(buffer.getvalue())


def test_describe_prints_one_json_object(keys_env):
    code, out = run_cli("describe")
    assert code == 0
    assert out["providers"]


def test_a_failure_exits_one_with_a_reason_instead_of_a_traceback(keys_env):
    code, out = run_cli("apply", '{"provider": "nope"}')
    assert code == 1
    assert out["error"].startswith("ValueError: Unknown ULTRON_PROVIDER")


def test_a_payload_file_keeps_the_key_out_of_argv(tmp_path, monkeypatch):
    seen = {}

    def fake_apply(values, *, check_model=False):
        seen.update(values)
        return {"saved": "x", "warnings": []}

    monkeypatch.setattr(setup_ui, "apply", fake_apply)
    payload = tmp_path / "p.json"
    payload.write_text('{"api_key": "nvapi-secret"}', encoding="utf-8")
    code, _ = run_cli("apply", f"@{payload}")
    assert code == 0
    assert seen["api_key"] == "nvapi-secret"


def test_a_payload_that_is_not_an_object_is_a_reported_error(tmp_path):
    payload = tmp_path / "p.json"
    payload.write_text("[1, 2]", encoding="utf-8")
    code, out = run_cli("apply", f"@{payload}")
    assert code == 1
    assert "Expected a JSON object" in out["error"]
