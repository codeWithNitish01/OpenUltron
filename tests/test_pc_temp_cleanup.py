"""Linux temp-directory discovery for PC temp cleanup."""

from pathlib import Path

from ultron.server import pc_control


def test_linux_temp_dirs_include_tmpdir(monkeypatch, tmp_path):
    """TMPDIR is used as the primary Linux temp directory."""
    tmpdir = tmp_path / "linux-tmp"
    tmpdir.mkdir()

    monkeypatch.setattr(pc_control.sys, "platform", "linux")
    monkeypatch.setenv("TMPDIR", str(tmpdir))
    monkeypatch.delenv("TMP", raising=False)
    monkeypatch.delenv("TEMP", raising=False)
    monkeypatch.setattr(pc_control.tempfile, "gettempdir", lambda: str(tmpdir))

    assert pc_control._temp_dirs() == [tmpdir, Path("/tmp")]


def test_linux_temp_dirs_fall_back_to_tmp(monkeypatch):
    """/tmp is included when no environment temp variable is set."""
    monkeypatch.setattr(pc_control.sys, "platform", "linux")
    monkeypatch.delenv("TMPDIR", raising=False)
    monkeypatch.delenv("TMP", raising=False)
    monkeypatch.delenv("TEMP", raising=False)
    monkeypatch.setattr(pc_control.tempfile, "gettempdir", lambda: "/tmp")

    assert pc_control._temp_dirs() == [Path("/tmp")]
