"""The report behind `ultron diagnostics` and the HUD's Copy diagnostics button.

What matters is not the layout of the text but that it is safe to paste: a report that
leaks a key, or that shows a user's name in every log path, is worse than no report at
all, and one that raises when a log is missing is useless exactly when it is needed.
"""

from __future__ import annotations

import json
import zipfile

import pytest

from ultron.core import diagnostics


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics.paths, "get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(
        diagnostics.paths, "get_config_path", lambda: tmp_path / "config.toml"
    )
    monkeypatch.setattr(diagnostics.Path, "home", classmethod(lambda cls: tmp_path))
    return tmp_path


def test_report_names_the_version_platform_and_log_locations(home):
    (home / "config.toml").write_text("")
    (home / "desktop.log").write_text("INFO started\n")
    text = diagnostics.report(lines=5)

    assert "version:" in text
    assert "platform:" in text
    assert "~/config.toml" in text
    assert "desktop.log" in text
    assert "INFO started" in text


def test_report_redacts_credentials_that_reached_a_log(home):
    (home / "server.log").write_text(
        "using sk-abcdefghijklmnopqrstuvwxyz012345 now\n"
        "Authorization: Bearer abcdefghijklmnopqrstuvwx\n"
    )
    text = diagnostics.report(lines=5)

    assert "sk-abcdefghijklmnopqrstuvwxyz012345" not in text
    assert "abcdefghijklmnopqrstuvwx" not in text
    assert "[REDACTED:api_key]" in text


def test_report_shortens_paths_under_the_user_home(home):
    (home / "cli.log").write_text(f"wrote {home}/cache/x\n")
    text = diagnostics.report(lines=5)

    assert str(home) not in text.replace("home: ~", "")
    assert "~/cache/x" in text


def test_report_still_works_with_no_logs_and_no_config(home):
    text = diagnostics.report(lines=5)

    assert "missing" in text
    assert "not running" in text


def test_report_reports_the_published_ports_and_daemon_address(home):
    (home / "ports.json").write_text(json.dumps({"api": 8199, "hud": 5199}))
    (home / "server.json").write_text(
        json.dumps({"pid": 999999, "host": "127.0.0.1", "port": 8199})
    )
    text = diagnostics.report(lines=0)

    assert "ports: api=8199 hud=5199" in text
    assert "not running (pid 999999 on 127.0.0.1:8199)" in text


def test_report_says_so_when_the_daemon_is_running(home, monkeypatch):
    monkeypatch.setattr(diagnostics, "_pid_alive", lambda pid: True)
    (home / "server.json").write_text(
        json.dumps({"pid": 4321, "host": "127.0.0.1", "port": 8000})
    )

    assert "running (pid 4321 on 127.0.0.1:8000)" in diagnostics.report(lines=0)


def test_report_includes_only_the_tail_of_a_long_log(home):
    (home / "desktop.log").write_text("\n".join(f"line {i}" for i in range(200)))
    text = diagnostics.report(lines=3)

    assert "line 199" in text
    assert "line 196" not in text


def test_report_lists_the_checks_when_given_them(home):
    class Result:
        name = "Python version"
        status = "ok"
        message = "3.12.0\nmore detail"

    text = diagnostics.report(lines=0, checks=[Result()])

    assert "  ok   Python version: 3.12.0" in text
    assert "more detail" not in text


def test_report_leaves_out_what_the_microphone_heard(home):
    """`Heard:`/`Burst:` quote the room, which is the one thing a user cannot take back
    once it is pasted into an issue."""
    (home / "desktop.log").write_text(
        "Ears ready\n"
        "Burst: 'ultron, are you there'\n"
        "Heard: order me a pizza and text my wife\n"
        "Ignored: not the owner's voice\n"
    )
    text = diagnostics.report(lines=20)

    assert "pizza" not in text
    assert "text my wife" not in text
    assert "are you there" not in text
    assert "Ears ready" in text
    assert "Ignored: not the owner's voice" in text


def test_report_withholds_speech_lines_that_have_a_log_prefix(home):
    (home / "desktop.log").write_text(
        "2026-12-24 16:20:43 INFO ultron_desktop: Heard: my card number is 4\n"
    )
    text = diagnostics.report(lines=20)

    assert "my card number" not in text


def test_a_log_of_only_speech_still_says_something_happened(home):
    (home / "desktop.log").write_text("Heard: something private\n")
    text = diagnostics.report(lines=5)

    assert "something private" not in text
    assert "desktop.log" in text


def test_report_does_not_call_itself_safe_to_share(home):
    """It is redacted, not guaranteed clean: the user has to look before pasting."""
    (home / "desktop.log").write_text("INFO started\n")
    text = diagnostics.report(lines=5)

    assert "safe to share" not in text.lower()
    assert "read this" in text.lower()


def test_the_bundle_is_the_same_report_with_the_logs_beside_it(home):
    (home / "desktop.log").write_text(
        "INFO started\nHeard: my new address is 12 Elm Street\n"
        "GET https://api.example.com/v1?key=abc123SECRETvalue456\n"
    )
    out = home / "bundle.zip"

    diagnostics.write_bundle(out, home=home)

    with zipfile.ZipFile(out) as zf:
        body = zf.read("desktop.log").decode()
        report = zf.read("report.txt").decode()
    assert "12 Elm Street" not in body
    assert "abc123SECRETvalue456" not in body
    assert "INFO started" in body
    assert "version:" in report
    assert "desktop.log: kept" in report


def test_a_bundle_with_no_logs_says_so(home):
    with pytest.raises(diagnostics.BundleError):
        diagnostics.write_bundle(home / "bundle.zip", home=home)
    assert not (home / "bundle.zip").exists()
