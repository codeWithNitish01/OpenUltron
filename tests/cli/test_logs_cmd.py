"""Tests for ``ultron logs`` — the file list, and the redacted bundle.

What goes into the bundle is the whole point of the command, so the tests check the
zip's contents: the log files, the rotated ones, and nothing else in the directory —
no ``cloud-keys.env``, no ``config.toml`` — with keys and the lines that quote the
microphone stripped on the way in.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner

from ultron.cli import logs_cmd
from ultron.core import diagnostics


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Ultron's home directory, with the logs a real install leaves behind."""
    monkeypatch.setattr(logs_cmd, "_home", lambda: tmp_path)
    (tmp_path / "desktop.log").write_text(
        "INFO started\n"
        "ERROR no brain (key sk-abcdefghijklmnopqrstuvwx)\n"
        "INFO Heard: order me a pizza\n"
        "INFO Burst: 'ultron are you there'\n"
    )
    (tmp_path / "desktop-services.log").write_text("INFO tray up\n")
    (tmp_path / "server.log.1").write_text("INFO old run\n")
    # Settings, not diagnostics: never listed, never bundled.
    (tmp_path / "config.toml").write_text("model = 'ultron-free'\n")
    (tmp_path / "cloud-keys.env").write_text("OPENAI=sk-abcdefghijklmnopqrstuvwx\n")
    return tmp_path


def _zip_of(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as zf:
        return {n: zf.read(n).decode() for n in zf.namelist()}


def test_it_lists_the_logs_and_says_where_they_are(home):
    result = CliRunner().invoke(logs_cmd.logs, [])

    assert result.exit_code == 0
    assert f"Logs are in {home}" in result.output
    assert "desktop.log" in result.output
    assert "desktop-services.log" in result.output
    assert "server.log.1" in result.output
    assert "cloud-keys.env" not in result.output
    assert "config.toml" not in result.output


def test_no_logs_yet_is_an_answer_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(logs_cmd, "_home", lambda: tmp_path)

    result = CliRunner().invoke(logs_cmd.logs, [])

    assert result.exit_code == 0
    assert "No log files there yet" in result.output


def test_zip_carries_the_logs_and_the_report_but_no_settings(home, tmp_path):
    out = tmp_path / "bundle.zip"
    result = CliRunner().invoke(logs_cmd.logs, ["--zip", "--out", str(out)])

    assert result.exit_code == 0
    names = set(_zip_of(out))
    assert names == {
        "desktop.log",
        "desktop-services.log",
        "server.log.1",
        "report.txt",
    }
    report = _zip_of(out)["report.txt"]
    assert str(home) in report
    assert "platform:" in report
    assert "keys and speech removed" in report
    assert "INFO started" not in report  # the log itself is in the archive


def test_a_key_in_a_log_never_reaches_the_zip(home, tmp_path):
    out = tmp_path / "bundle.zip"
    CliRunner().invoke(logs_cmd.logs, ["--zip", "--out", str(out)])

    body = _zip_of(out)["desktop.log"]
    assert "sk-abcdefghijklmnopqrstuvwx" not in body
    assert "[REDACTED:api_key]" in body
    assert "no brain" in body  # the line is still readable


def test_speech_never_reaches_the_zip(home, tmp_path):
    """The bundle goes on a public issue; the room's words stay home."""
    out = tmp_path / "bundle.zip"
    CliRunner().invoke(logs_cmd.logs, ["--zip", "--out", str(out)])

    kept = _zip_of(out)
    assert "pizza" not in kept["desktop.log"]
    assert "ultron are you there" not in kept["desktop.log"]
    assert "pizza" not in kept["report.txt"]
    assert "INFO started" in kept["desktop.log"]


def test_a_key_in_the_report_is_stripped_too(tmp_path, monkeypatch):
    """The home path is printed in the report; a key-shaped path must not survive it."""
    monkeypatch.setattr(logs_cmd, "_home", lambda: tmp_path)
    (tmp_path / "desktop.log").write_text("INFO started\n")
    out = tmp_path / "bundle.zip"

    CliRunner().invoke(logs_cmd.logs, ["--zip", "--out", str(out)])

    assert "sk-" not in _zip_of(out)["report.txt"]


def test_zip_with_no_logs_fails_loudly_instead_of_writing_an_empty_one(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(logs_cmd, "_home", lambda: tmp_path)
    out = tmp_path / "bundle.zip"

    result = CliRunner().invoke(logs_cmd.logs, ["--zip", "--out", str(out)])

    assert result.exit_code == 1
    assert "No log files in" in result.output
    assert not out.exists()


def test_a_huge_log_is_cut_from_the_end_and_the_bundle_says_so(home, tmp_path):
    """The newest lines are the ones that explain a crash; the cut must not start
    mid-line, or the reader sees half a timestamp."""
    big = home / "desktop.log"
    big.write_text("".join(f"INFO line {i}\n" for i in range(200_000)))
    out = tmp_path / "bundle.zip"

    result = CliRunner().invoke(logs_cmd.logs, ["--zip", "--out", str(out)])

    assert result.exit_code == 0
    kept = _zip_of(out)
    body = kept["desktop.log"]
    assert len(body) <= diagnostics.BUNDLE_BYTES + 1024
    assert body.startswith("INFO line ")
    assert "INFO line 199999" in body
    assert "desktop.log:" in kept["report.txt"]
    assert "truncated" in kept["report.txt"]


def test_without_out_the_bundle_lands_in_the_working_directory(
    home, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)

    CliRunner().invoke(logs_cmd.logs, ["--zip"])

    zips = list(tmp_path.glob("ultron-logs-*.zip"))
    assert len(zips) == 1 and zipfile.is_zipfile(zips[0])


def test_a_big_log_is_cut_to_its_newest_bytes_on_a_line_boundary(home, monkeypatch):
    """A crash explains itself at the end of the file, and the reader must not get half
    a line as the first thing in the bundle."""
    monkeypatch.setattr(logs_cmd.diagnostics, "BUNDLE_BYTES", 200)
    (home / "desktop.log").write_text("".join(f"INFO line {i}\n" for i in range(500)))
    out = home / "bundle.zip"

    result = CliRunner().invoke(logs_cmd.logs, ["--zip", "--out", str(out)])

    assert result.exit_code == 0
    body = _zip_of(out)["desktop.log"]
    assert len(body) <= 200
    assert body.startswith("INFO line ")
    assert "INFO line 499" in body
    assert "desktop.log: " in _zip_of(out)["report.txt"]
    assert "truncated" in _zip_of(out)["report.txt"]


def test_the_command_is_reachable_as_ultron_logs():
    from ultron.cli import cli

    result = CliRunner().invoke(cli, ["logs", "--help"])

    assert result.exit_code == 0
    assert "--zip" in result.output


def test_diagnostics_zip_writes_the_same_redacted_bundle(home, tmp_path, monkeypatch):
    """`ultron diagnostics --zip` and `ultron logs --zip` must not differ: one redaction."""
    from ultron.cli import doctor_cmd

    monkeypatch.setattr(diagnostics.paths, "get_config_dir", lambda: home)
    out = tmp_path / "diag.zip"

    result = CliRunner().invoke(
        doctor_cmd.diagnostics, ["--no-checks", "--zip", "--out", str(out)]
    )

    assert result.exit_code == 0
    assert "Bundle:" in result.stderr
    kept = _zip_of(out)
    assert "desktop.log" in kept and "report.txt" in kept
    assert "sk-abcdefghijklmnopqrstuvwx" not in kept["desktop.log"]
    assert "pizza" not in kept["desktop.log"]
    assert "version:" in kept["report.txt"]
