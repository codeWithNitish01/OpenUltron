"""First-time setup: the questions, skipping them, and the keys file they write."""

from __future__ import annotations

import pytest

from ultron import first_run
from ultron.server.ultron_brain import PROVIDERS


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    monkeypatch.setattr(first_run, "ollama_list", ollama({DEFAULT: [QWEN]}))
    monkeypatch.setattr(first_run, "check_key", lambda base, key: True)
    return tmp_path


DEFAULT = "http://localhost:11434"
QWEN = first_run.LocalModel("qwen3.5:2b", 2.7, True)
CODER = first_run.LocalModel("qwen2.5-coder:7b", 4.7, False)
BIG_QWEN = first_run.LocalModel("qwen3.5:9b", 6.6, True)
# The two Ollama answers when it is found with qwen3.5:2b: use it, keep that model.
OLLAMA_OK = ("", "")
# The cloud screen-reading question, asked when a key for an image AI is set:
# Enter keeps the default, which is no.
NO_CLOUD_SCREEN = ""
# The backup AIs question, after the main AI's: Enter keeps none.
NO_BACKUPS = ""
# The image AIs order, asked after a yes to the cloud: Enter keeps it.
SAME_ORDER = ""


def ollama(by_url):
    """A fake ollama_list: the models of each Ollama address that answers."""
    return lambda url=None: by_url.get(first_run.ollama_url(url))


def scripted(*answers):
    """An ask() that gives these answers in order, and records the questions."""
    asked, queue = [], list(answers)

    def ask(question):
        asked.append(question)
        if not queue:
            raise AssertionError(f"Unexpected question: {question}")
        answer = queue.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    ask.asked = asked
    return ask


def run(*answers, **kw):
    ask = scripted(*answers)
    return first_run.run(ask=ask, secret=ask, say=lambda s: None, **kw), ask


def test_every_choice_is_a_provider_the_brain_knows():
    for c in first_run.CHOICES:
        assert not c.provider or c.provider in PROVIDERS


def test_nvidia_setup():
    values, _ = run(
        "1",
        "nvapi-test-key-123456",
        "",
        NO_BACKUPS,
        *OLLAMA_OK,
        NO_CLOUD_SCREEN,
        "n",
        "",
    )
    assert values["DEFAULT_TEXT_PROVIDER"] == "nvidia"
    assert values["NVIDIA_API_KEY"] == "nvapi-test-key-123456"
    assert values["ULTRON_BRAIN_MODEL"] == ""  # empty = the provider's default


def test_skip_at_the_first_question():
    values, _ = run("s")
    assert values is None


@pytest.mark.parametrize("stop", [KeyboardInterrupt(), EOFError()])
def test_ctrl_c_or_closed_input_skips(stop):
    values, _ = run("1", stop)
    assert values is None


def test_refused_key_can_be_typed_again(monkeypatch):
    results = iter([False, True])
    monkeypatch.setattr(first_run, "check_key", lambda base, key: next(results))
    values, _ = run(
        "1",
        "bad-key-123456789",
        "y",
        "good-key-123456789",
        "",
        NO_BACKUPS,
        *OLLAMA_OK,
        NO_CLOUD_SCREEN,
        "n",
        "",
    )
    assert values["NVIDIA_API_KEY"] == "good-key-123456789"


def test_custom_provider_asks_for_its_address():
    values, _ = run(
        "8",
        "api.example.com",
        "https://api.example.com/v1",
        "sk-1",
        "m1",
        NO_BACKUPS,
        *OLLAMA_OK,
        "n",
        "",
    )
    assert values["DEFAULT_TEXT_PROVIDER"] == "custom"
    assert values["ULTRON_API_BASE"] == "https://api.example.com/v1"
    assert values["ULTRON_API_KEY"] == "sk-1"
    assert values["ULTRON_BRAIN_MODEL"] == "m1"


def test_local_only_clears_the_provider(home):
    first_run.write_keys({"ULTRON_PROVIDER": "nvidia", "NVIDIA_API_KEY": "k"})
    values, _ = run("10", *OLLAMA_OK, NO_CLOUD_SCREEN, "n", "", first_time=False)
    assert values["DEFAULT_TEXT_PROVIDER"] == values["ULTRON_PROVIDER"] == ""
    assert values["NVIDIA_API_KEY"] == "k"  # kept for later


def test_rerun_keeps_current_values_on_enter(home):
    first_run.write_keys({"ULTRON_PROVIDER": "gemini", "GEMINI_API_KEY": "g" * 20})
    values, ask = run(
        "", "", "", NO_BACKUPS, *OLLAMA_OK, NO_CLOUD_SCREEN, "n", "", first_time=False
    )
    assert values["DEFAULT_TEXT_PROVIDER"] == "gemini"  # moved from ULTRON_PROVIDER
    assert values["ULTRON_PROVIDER"] == ""
    assert values["GEMINI_API_KEY"] == "g" * 20
    assert any("Enter keeps gggggg...gggg" in q for q in ask.asked)


def test_extras():
    values, _ = run(
        "1", "", "", NO_BACKUPS, *OLLAMA_OK, "y", "Asha", "Pune", "", "", "", "", ""
    )
    assert values["ULTRON_CREATOR"] == "Asha"
    assert values["ULTRON_HOME_CITY"] == "Pune"


def test_declining_to_save():
    values, _ = run("1", "", "", NO_BACKUPS, *OLLAMA_OK, "n", "n")
    assert values is None


def test_file_has_every_setting_and_keeps_unknown_ones(home):
    path = first_run.write_keys({"NVIDIA_API_KEY": "abc", "MY_OWN": "x=1"})
    text = path.read_text(encoding="utf-8")
    for _, key_name, _ in PROVIDERS.values():
        assert f"\n{key_name}=" in text
    assert "\nDEFAULT_TEXT_PROVIDER=\n" in text and "\nIMAGE_PROVIDERS=\n" in text
    assert "\nULTRON_PROVIDER=" not in text  # the older name isn't written
    values = first_run.read_keys(path)
    assert values.pop("NVIDIA_API_KEY") == "abc"
    assert values.pop("MY_OWN") == "x=1"
    assert not any(values.values())  # everything else is there, empty


def test_first_start_without_a_console_makes_an_empty_file(home):
    path = first_run.ensure(interactive=False, say=lambda s: None)
    assert path.exists()
    assert not any(first_run.read_keys(path).values())


def test_existing_file_is_left_alone(home):
    path = first_run.write_keys({"NVIDIA_API_KEY": "keep"})
    first_run.ensure(interactive=False, say=lambda s: None)
    assert first_run.read_keys(path)["NVIDIA_API_KEY"] == "keep"


def test_mask_never_shows_a_short_secret():
    assert first_run.mask("") == "(not set)"
    assert first_run.mask("short") == "********"
    assert first_run.mask("nvapi-abcdefghijklmnop") == "nvapi-...mnop"


# -- local AI (Ollama) --------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "url"),
    [
        ("", "http://localhost:11434"),
        ("localhost", "http://localhost:11434"),
        (":11435", "http://localhost:11435"),
        ("192.168.1.20", "http://192.168.1.20:11434"),
        ("0.0.0.0:11434", "http://localhost:11434"),  # Ollama's own bind form
        ("http://127.0.0.1:11434/", "http://127.0.0.1:11434"),
        ("https://ollama.example.com:443", "https://ollama.example.com:443"),
    ],
)
def test_ollama_addresses_people_type(typed, url):
    assert first_run.ollama_url(typed) == url


def test_found_ollama_is_saved_with_its_model():
    values, _ = run("10", *OLLAMA_OK, "n", "")
    assert values["OLLAMA_HOST"] == DEFAULT
    assert values["OMNIROUTE_LOCAL_FALLBACK"] == "qwen3.5:2b"
    assert values["ULTRON_VISION_MODEL"] == "qwen3.5:2b"  # it reads images too


def test_existing_model_without_vision_gets_a_screen_reader(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({DEFAULT: [CODER]}))
    pulled = []
    monkeypatch.setattr(
        first_run, "pull", lambda url, name, say: pulled.append((url, name)) or True
    )
    # use this Ollama, model 1 (coder), screen reader: d (download), yes download
    values, ask = run("10", "", "1", "d", "", "n", "")
    assert values["OMNIROUTE_LOCAL_FALLBACK"] == "qwen2.5-coder:7b"
    assert values["ULTRON_VISION_MODEL"] == "qwen3.5:2b"
    assert pulled == [(DEFAULT, "qwen3.5:2b")]


def test_ollama_on_another_port(monkeypatch):
    other = "http://localhost:11435"
    monkeypatch.setattr(first_run, "ollama_list", ollama({other: [QWEN]}))
    values, _ = run("10", ":11435", "", "n", "")
    assert values["OLLAMA_HOST"] == other
    assert values["OMNIROUTE_LOCAL_FALLBACK"] == "qwen3.5:2b"


def test_ollama_on_another_pc_by_choice(monkeypatch):
    """Ollama answers here, but the user points Ultron at another one."""
    lan = "http://192.168.1.20:11434"
    found = ollama({DEFAULT: [QWEN], lan: [CODER, QWEN]})
    monkeypatch.setattr(first_run, "ollama_list", found)
    values, _ = run("10", "n", "192.168.1.20", "1", "", "n", "")
    assert values["OLLAMA_HOST"] == lan
    assert values["OMNIROUTE_LOCAL_FALLBACK"] == "qwen2.5-coder:7b"
    assert values["ULTRON_VISION_MODEL"] == "qwen3.5:2b"  # the vision one, by default


def test_no_ollama_can_be_skipped(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({}))
    values, _ = run("10", "", "n", "")
    assert not values.get("OLLAMA_HOST")


def test_unreachable_address_can_be_saved_for_later(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({}))
    values, _ = run("10", "10.0.0.5", "n", "y", "n", "")
    assert values["OLLAMA_HOST"] == "http://10.0.0.5:11434"


def test_no_screen_reader_is_allowed(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({DEFAULT: [CODER]}))
    values, _ = run("10", "", "1", "-", "n", "")
    assert values["ULTRON_VISION_MODEL"] == ""


class FakeStream:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        return iter(self.lines)


def test_pull_shows_progress_and_finishes(monkeypatch):
    lines = [
        '{"status": "pulling manifest"}',
        '{"status": "pulling abc", "total": 100, "completed": 5}',
        '{"status": "pulling abc", "total": 100, "completed": 7}',
        '{"status": "pulling abc", "total": 100, "completed": 55}',
        '{"status": "success"}',
    ]
    monkeypatch.setattr(first_run.httpx, "stream", lambda *a, **k: FakeStream(lines))
    said = []
    assert first_run.pull(DEFAULT, "qwen3.5:2b", said.append) is True
    assert said == [
        "  pulling manifest",
        "  pulling abc 5%",
        "  pulling abc 55%",
        "  success",
    ]


def test_pull_reports_ollamas_error(monkeypatch):
    lines = ['{"error": "pull model manifest: file does not exist"}']
    monkeypatch.setattr(first_run.httpx, "stream", lambda *a, **k: FakeStream(lines))
    said = []
    assert first_run.pull(DEFAULT, "nope", said.append) is False
    assert "file does not exist" in said[-1]


# -- screen reading in the cloud: only with the user's yes ----------------------------


def screen_question(ask):
    return [q for q in ask.asked if "screenshots to the cloud" in q]


def test_cloud_screen_reading_is_off_unless_the_user_says_yes():
    values, ask = run(
        "1", "nvapi-test-key-123456", "", NO_BACKUPS, *OLLAMA_OK, "", "n", ""
    )
    assert screen_question(ask) and screen_question(ask)[0].endswith("[y/N]: ")
    assert values["ULTRON_SCREEN_CLOUD"] == "0"  # a no is kept: not asked at each start


def test_yes_allows_cloud_screen_reading():
    values, _ = run(
        "1",
        "nvapi-test-key-123456",
        "",
        NO_BACKUPS,
        *OLLAMA_OK,
        "y",
        SAME_ORDER,
        "n",
        "",
    )
    assert values["ULTRON_SCREEN_CLOUD"] == "1"


def test_asked_even_with_no_local_reader(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({}))
    # no Ollama: skip its address; then yes to the cloud
    values, ask = run(
        "1", "nvapi-test-key-123456", "", NO_BACKUPS, "", "y", SAME_ORDER, "n", ""
    )
    assert screen_question(ask)
    assert values["ULTRON_SCREEN_CLOUD"] == "1"


def test_not_asked_without_a_vision_key():
    values, ask = run("10", *OLLAMA_OK, "n", "")
    assert not screen_question(ask)
    assert not values.get("ULTRON_SCREEN_CLOUD")


def test_rerun_offers_the_current_answer_and_can_take_it_back(home):
    first_run.write_keys(
        {
            "ULTRON_PROVIDER": "nvidia",
            "NVIDIA_API_KEY": "n" * 20,
            "ULTRON_SCREEN_CLOUD": "1",
        }
    )
    values, ask = run(
        "", "", "", NO_BACKUPS, *OLLAMA_OK, "n", "n", "", first_time=False
    )
    assert screen_question(ask)[0].endswith("[Y/n]: ")  # the current yes is the default
    assert values["ULTRON_SCREEN_CLOUD"] == "0"


def test_the_setting_is_in_the_file_with_its_explanation(home):
    text = first_run.write_keys({"ULTRON_SCREEN_CLOUD": "1"}).read_text("utf-8")
    assert "\nULTRON_SCREEN_CLOUD=1\n" in text
    assert "never while" in text and "password" in text


# -- at each start: the local setup is checked again, consent asked if never asked --

NVIDIA = {"ULTRON_PROVIDER": "nvidia", "NVIDIA_API_KEY": "n" * 20}


def review(keys, *answers):
    ask = scripted(*answers)
    return first_run.review(ask, lambda s: None, keys), ask


def test_review_asks_nothing_when_all_is_well(home):
    keys = {**NVIDIA, "OMNIROUTE_LOCAL_FALLBACK": "qwen3.5:2b"}
    assert review(keys)[0] is None  # no question asked (it would fail)
    assert not first_run.keys_file().exists()  # nothing saved


def test_review_offers_an_installed_model_for_a_missing_one(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({DEFAULT: [CODER, BIG_QWEN]}))
    values, ask = review({**NVIDIA, "ULTRON_SCREEN_CLOUD": "0"}, "", "")
    assert values["OMNIROUTE_LOCAL_FALLBACK"] == "qwen2.5-coder:7b"
    assert values["ULTRON_VISION_MODEL"] == "qwen3.5:9b"  # one that reads images
    assert first_run.read_keys()["ULTRON_VISION_MODEL"] == "qwen3.5:9b"  # saved


def test_review_saves_nothing_on_no(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({DEFAULT: [CODER, BIG_QWEN]}))
    values, _ = review({**NVIDIA, "ULTRON_SCREEN_CLOUD": "0"}, "n", "n")
    assert values is None
    assert not first_run.keys_file().exists()


def test_review_asks_consent_once_when_nothing_reads_the_screen(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({}))  # no Ollama
    values, ask = review(dict(NVIDIA), "")
    assert screen_question(ask)[0].endswith("[y/N]: ")
    assert values["ULTRON_SCREEN_CLOUD"] == "0"
    # answered: the next start asks nothing
    assert review(values)[0] is None


def test_review_does_not_ask_again_after_a_yes_or_without_a_key(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({}))
    assert review({**NVIDIA, "ULTRON_SCREEN_CLOUD": "1"})[0] is None
    no_images = {"ULTRON_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "d" * 20}
    assert review(no_images)[0] is None  # DeepSeek can't read images


def test_review_asks_consent_when_the_reader_cant_read_images(monkeypatch):
    monkeypatch.setattr(first_run, "ollama_list", ollama({DEFAULT: [CODER]}))
    keys = {**NVIDIA, "OMNIROUTE_LOCAL_FALLBACK": "qwen2.5-coder:7b"}
    keys["ULTRON_VISION_MODEL"] = "qwen2.5-coder:7b"
    values, ask = review(keys, "y")
    assert screen_question(ask)
    assert values["ULTRON_SCREEN_CLOUD"] == "1"


# -- backup AIs and the image AIs' order --------------------------------------------


def numbered(ask, question_part):
    return [q for q in ask.asked if question_part in q]


def test_backups_are_saved_in_order_and_their_keys_asked():
    # NVIDIA main; backups: the 2nd and 1st listed (Gemini, then OpenRouter; NVIDIA,
    # the main AI, isn't listed); their keys are asked in that order
    values, ask = run(
        "1", "n" * 20, "", "2,1", "g" * 20, "o" * 20, *OLLAMA_OK, "", "n", ""
    )
    assert values["TEXT_PROVIDERS"] == "gemini,openrouter"
    assert values["OPENROUTER_API_KEY"] == "o" * 20
    assert values["GEMINI_API_KEY"] == "g" * 20
    assert numbered(ask, "Backups, in order")


def test_backups_keep_their_own_model_and_dash_clears(home):
    first_run.write_keys(
        {
            "DEFAULT_TEXT_PROVIDER": "nvidia",
            "NVIDIA_API_KEY": "n" * 20,
            "TEXT_PROVIDERS": "openrouter=some/model:free",
            "OPENROUTER_API_KEY": "o" * 20,
        }
    )
    values, ask = run("", "", "", "", *OLLAMA_OK, "", "n", "", first_time=False)
    assert values["TEXT_PROVIDERS"] == "openrouter=some/model:free"
    assert numbered(ask, "Backups, in order")[0].endswith("[1; - for none]: ")
    values, _ = run("", "", "", "-", *OLLAMA_OK, "", "n", "", first_time=False)
    assert values["TEXT_PROVIDERS"] == ""


def test_image_ais_order_is_asked_after_a_yes():
    # yes to the cloud, then: Gemini first (3), then NVIDIA (1); Gemini's key
    values, ask = run(
        "1", "n" * 20, "", NO_BACKUPS, *OLLAMA_OK, "y", "3,1", "g" * 20, "n", ""
    )
    assert values["DEFAULT_IMAGE_PROVIDER"] == "gemini"
    assert values["IMAGE_PROVIDERS"] == "nvidia"
    assert values["GEMINI_API_KEY"] == "g" * 20


def test_no_image_ai_picked_means_no_cloud():
    values, _ = run("1", "n" * 20, "", NO_BACKUPS, *OLLAMA_OK, "y", "-", "n", "")
    assert values["ULTRON_SCREEN_CLOUD"] == "0"


def test_consent_names_the_image_ais_in_order():
    said = []
    ask = scripted("1", "n" * 20, "", NO_BACKUPS, *OLLAMA_OK, "", "n", "")
    first_run.run(ask=ask, secret=ask, say=said.append)
    assert any("now: NVIDIA Nemotron, then OpenRouter free models" in s for s in said)


def test_a_gemini_key_alone_can_read_images(home):
    v = {"GEMINI_API_KEY": "g" * 20}
    assert first_run.cloud_images_possible(v)
    assert not first_run.cloud_images_possible({"DEEPSEEK_API_KEY": "d" * 20})
