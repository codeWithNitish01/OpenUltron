"""Start Ultron.cmd's launcher: its checks, and how it reads the app starting up."""

from __future__ import annotations

import pytest

from ultron import first_run, launcher


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(launcher, "say", lambda text="": None)
    monkeypatch.setattr(launcher.time, "sleep", lambda s: None)


def texts(checks):
    return [(c.ok, c.text) for c in checks]


def test_provider_without_its_key_warns():
    found = launcher.check_ai({"ULTRON_PROVIDER": "nvidia"})
    assert (False, "NVIDIA_API_KEY is empty: cloud answers will fail") in texts(found)


def test_provider_with_its_key_is_fine():
    found = launcher.check_ai({"ULTRON_PROVIDER": "nvidia", "NVIDIA_API_KEY": "k"})
    assert all(c.ok for c in found)


def test_unknown_provider_warns():
    assert not launcher.check_ai({"ULTRON_PROVIDER": "nope"})[0].ok


def test_no_provider_and_no_omniroute_means_local_only(monkeypatch):
    monkeypatch.setattr(first_run, "omniroute_installed", lambda: False)
    (check,) = launcher.check_ai({})
    assert not check.ok and "local model only" in check.text


QWEN2 = first_run.LocalModel("qwen3.5:2b", 2.7, True)
QWEN9 = first_run.LocalModel("qwen3.5:9b", 6.6, True)
CODER = first_run.LocalModel("coder:7b", 4.7, False)
HERE = "http://localhost:11434"


@pytest.fixture
def ollama(monkeypatch):
    """Fake Ollamas: address -> models; nothing answers anywhere else."""
    found: dict[str, list] = {}
    monkeypatch.setattr(
        first_run, "ollama_list", lambda url=None: found.get(first_run.ollama_url(url))
    )
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    return found


def test_with_cloud_a_missing_local_model_is_only_info(ollama):
    """The brain asks the cloud first: no local model only means no offline backup."""
    ollama[HERE] = [QWEN9]
    keys = {
        "OMNIROUTE_LOCAL_FALLBACK": "qwen3.5:2b",
        "ULTRON_VISION_MODEL": "qwen3.5:9b",
    }
    checks = launcher.check_local(keys, cloud=True)
    backup = checks[1]
    assert not backup.ok and backup.info
    assert "answers come from the cloud" in backup.text
    assert checks[2].ok  # screen reading works with qwen3.5:9b


def test_without_cloud_a_missing_local_model_is_a_problem(ollama):
    ollama[HERE] = [QWEN9]
    checks = launcher.check_local({}, cloud=False)
    assert not checks[1].ok and not checks[1].info
    assert "Ultron can't answer" in checks[1].text
    assert checks[1].fix.endswith("ollama pull qwen3.5:2b")


def test_with_cloud_no_ollama_only_turns_screen_reading_off(ollama):
    backup, screen = launcher.check_local({}, cloud=True)
    assert backup.info and "with no offline backup" in backup.text
    assert not screen.ok and not screen.info and "needs Ollama" in screen.text


def test_without_cloud_no_ollama_is_a_problem(ollama):
    (check,) = launcher.check_local({}, cloud=False)
    assert not check.ok and not check.info and "can't answer" in check.text


def test_missing_screen_reader_points_to_one_you_have(ollama):
    ollama[HERE] = [CODER, QWEN9]
    keys = {"OMNIROUTE_LOCAL_FALLBACK": "coder:7b"}
    screen = launcher.check_local(keys, cloud=True)[-1]
    assert "is off: qwen3.5:2b isn't in Ollama" in screen.text
    assert screen.fix.startswith("set ULTRON_VISION_MODEL=qwen3.5:9b")


def test_screen_reader_that_cant_read_images_is_flagged(ollama):
    ollama[HERE] = [CODER, QWEN2]
    keys = {"OMNIROUTE_LOCAL_FALLBACK": "coder:7b", "ULTRON_VISION_MODEL": "coder:7b"}
    screen = launcher.check_local(keys, cloud=True)[-1]
    assert "coder:7b can't read images" in screen.text
    assert "ULTRON_VISION_MODEL=qwen3.5:2b" in screen.fix


def test_saved_ollama_and_models_are_checked(ollama):
    lan = "http://192.168.1.20:11434"
    ollama[lan] = [CODER, QWEN2]
    keys = {
        "OLLAMA_HOST": lan,
        "OMNIROUTE_LOCAL_FALLBACK": "coder:7b",
        "ULTRON_VISION_MODEL": "qwen3.5:2b",
    }
    assert texts(launcher.check_local(keys, cloud=False)) == [
        (True, f"Ollama at {lan}"),
        (True, "Local model (answers): coder:7b"),
        (True, "Screen reading (stays on this PC): qwen3.5:2b"),
    ]


def test_cloud_is_set_up_when_the_provider_has_its_key(monkeypatch):
    monkeypatch.setattr(first_run, "omniroute_installed", lambda: False)
    assert launcher.has_cloud({"ULTRON_PROVIDER": "nvidia", "NVIDIA_API_KEY": "k"})
    assert not launcher.has_cloud({"ULTRON_PROVIDER": "nvidia"})
    assert not launcher.has_cloud({"ULTRON_PROVIDER": "custom", "ULTRON_API_KEY": "k"})
    assert not launcher.has_cloud({})
    monkeypatch.setattr(first_run, "omniroute_installed", lambda: True)
    assert launcher.has_cloud({})


def test_ollamas_own_host_form_in_windows_is_flagged(ollama, monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0")
    ollama[HERE] = [QWEN2]
    first = launcher.check_local({}, cloud=True)[0]
    assert not first.ok and "'0.0.0.0'" in first.text
    assert "http://localhost:11434" in first.fix


class Proc:
    def __init__(self, code=None):
        self.returncode = code

    def poll(self):
        return self.returncode


def line(level, msg):
    return f"2026-12-20 20:00:00,000 {level} ultron.desktop: {msg}\n"


def test_follow_succeeds_once_the_server_and_mic_are_up(tmp_path, monkeypatch):
    log = tmp_path / "desktop.log"
    log.write_text(line("INFO", "Starting Ultron server") + line("INFO", "Ears ready"))
    monkeypatch.setattr(launcher, "server_up", lambda port=8000: True)
    assert launcher.follow(Proc(), log, 0) is True


def test_follow_fails_on_the_apps_error(tmp_path, monkeypatch):
    log = tmp_path / "desktop.log"
    log.write_text(
        line("ERROR", "Ultron isn't running: The Ultron server didn't start")
    )
    monkeypatch.setattr(launcher, "server_up", lambda port=8000: False)
    assert launcher.follow(Proc(), log, 0) is False


def test_follow_fails_when_the_app_exits(tmp_path, monkeypatch):
    log = tmp_path / "desktop.log"
    log.write_text("")
    monkeypatch.setattr(launcher, "server_up", lambda port=8000: False)
    assert launcher.follow(Proc(code=1), log, 0) is False


def test_follow_reads_only_new_whole_lines(tmp_path):
    log = tmp_path / "desktop.log"
    log.write_bytes(b"old line\nnew line\npartial")
    lines, offset = launcher.new_lines(log, len(b"old line\n"))
    assert lines == ["new line"]
    assert offset == len(b"old line\nnew line\n")


def test_screen_reading_in_the_cloud_shows_as_info_when_allowed(ollama):
    ollama[HERE] = [CODER]
    keys = {
        "OMNIROUTE_LOCAL_FALLBACK": "coder:7b",
        "ULTRON_SCREEN_CLOUD": "1",
        "NVIDIA_API_KEY": "k",
    }
    screen = launcher.check_local(keys, cloud=True)[-1]
    assert screen.info and "uses the cloud (you allowed it)" in screen.text


def test_allowed_but_no_vision_key_is_still_off(ollama):
    ollama[HERE] = [CODER]
    keys = {"OMNIROUTE_LOCAL_FALLBACK": "coder:7b", "ULTRON_SCREEN_CLOUD": "1"}
    screen = launcher.check_local(keys, cloud=True)[-1]
    assert not screen.info and "is off" in screen.text


def test_no_ollama_with_cloud_screen_reading_allowed(ollama):
    keys = {"ULTRON_SCREEN_CLOUD": "1", "NVIDIA_API_KEY": "k"}
    backup, screen = launcher.check_local(keys, cloud=True)
    assert backup.info and screen.info and "uses the cloud" in screen.text


def test_a_no_to_the_cloud_is_shown(ollama):
    keys = {"ULTRON_PROVIDER": "nvidia", "NVIDIA_API_KEY": "k"}
    found = launcher.check_local({**keys, "ULTRON_SCREEN_CLOUD": "0"})
    assert any("you said no to the cloud" in c.text for c in found)
    ollama[HERE] = [CODER]
    keys["OMNIROUTE_LOCAL_FALLBACK"] = keys["ULTRON_VISION_MODEL"] = "coder:7b"
    found = launcher.check_local({**keys, "ULTRON_SCREEN_CLOUD": "0"})
    assert any("can't read images (you said no" in c.text for c in found)


def test_review_runs_only_with_a_console(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path))
    first_run.write_keys({"ULTRON_PROVIDER": "nvidia"})
    calls = []
    monkeypatch.setattr(first_run, "review", lambda *a: calls.append(a))
    monkeypatch.setattr(launcher, "check_local", lambda keys: [])
    monkeypatch.setattr(launcher, "check_install", lambda: [])
    for tty in (False, True):
        monkeypatch.setattr(launcher.sys.stdin, "isatty", lambda: tty, raising=False)
        assert launcher.main(["--no-start"]) == 0
    assert len(calls) == 1


# -- after a crash: say so, and stop what that run left behind ----------------------


def test_a_left_marker_with_a_dead_pid_means_a_crash(tmp_path):
    marker = tmp_path / "desktop.running"
    marker.write_text('{"pid": 999999999, "started": 0}', "utf-8")
    assert launcher.last_crash(marker)
    assert not marker.exists()  # said once
    assert launcher.last_crash(marker) is None


def test_no_marker_after_a_clean_exit(tmp_path):
    assert launcher.last_crash(tmp_path / "desktop.running") is None


def test_a_running_tray_is_not_a_crash(tmp_path, monkeypatch):
    import os

    import psutil

    marker = tmp_path / "desktop.running"
    marker.write_text(f'{{"pid": {os.getpid()}, "started": 0}}', "utf-8")
    monkeypatch.setattr(
        psutil.Process,
        "cmdline",
        lambda self: ["pythonw", "-m", "ultron.ultron_desktop"],
    )
    assert launcher.last_crash(marker) is None and marker.exists()


@pytest.mark.parametrize(
    "cmd",
    [
        r'"E:\x\.venv\Scripts\python.exe" -m ultron.cli serve --port 8000',
        r'"E:\x\.venv\Scripts\python.exe" "E:\x\.venv\Scripts\ultron.exe" gui',
        r'"E:\x\.venv\Scripts\python.exe" -m ultron.cli gui --no-browser --no-server',
        "node "
        + str(launcher.ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js")
        + " --port 5173",
        r'node "D:\nodejs\npm-cli.js" run dev -- --port 5173 --strictPort',
    ],
)
def test_leftovers_are_ultrons_own_services(cmd):
    assert launcher.is_leftover(cmd)


@pytest.mark.parametrize(
    "cmd",
    [
        "node other-app/node_modules/vite/bin/vite.js --port 5173",
        "python -m http.server 8000",
        r'"C:\Program Files\Ollama\ollama.exe" serve',
        "pythonw -m ultron.ultron_desktop --open",  # the tray: not a leftover
        r'node "D:\nodejs\npm-cli.js" run dev',  # someone else's dev server
    ],
)
def test_other_apps_are_never_leftovers(cmd):
    assert not launcher.is_leftover(cmd)


def test_backups_are_listed_and_one_without_a_key_warns():
    keys = {
        "DEFAULT_TEXT_PROVIDER": "nvidia",
        "NVIDIA_API_KEY": "k",
        "TEXT_PROVIDERS": "gemini,openrouter",
        "GEMINI_API_KEY": "g",
    }
    found = texts(launcher.check_ai(keys))
    assert (True, "Backup AIs: gemini") in found
    assert (
        False,
        "Backup AI openrouter has no key (OPENROUTER_API_KEY): skipped",
    ) in found


def test_the_old_provider_name_still_works():
    found = launcher.check_ai({"ULTRON_PROVIDER": "nvidia", "NVIDIA_API_KEY": "k"})
    assert (True, "AI: nvidia") in texts(found)
