"""Windows Desktop / Start Menu shortcut creation (``ultron.shortcuts``)."""

from __future__ import annotations

import subprocess
import sys

import pytest

from ultron import launcher, shortcuts


def test_desktop_and_start_menu_dirs_honour_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    monkeypatch.setenv("ULTRON_START_MENU_DIR", str(tmp_path / "Menu"))
    assert shortcuts.desktop_dir() == tmp_path / "Desk"
    assert shortcuts.start_menu_dir() == tmp_path / "Menu"


def test_shortcut_targets_point_at_start_ultron_cmd(tmp_path):
    paths = shortcuts.shortcut_targets(tmp_path)
    assert paths["target"] == tmp_path / "Start Ultron.cmd"
    assert paths["working_dir"] == tmp_path
    assert paths["icon"] == tmp_path / "frontend" / "public" / "favicon.ico"
    assert paths["desktop"].name == "OpenUltron.lnk"
    assert paths["start_menu"].name == "OpenUltron.lnk"


def test_create_shortcut_runs_powershell_with_wscript_shell(monkeypatch, tmp_path):
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(shortcuts.subprocess, "run", fake_run)
    icon = tmp_path / "icon.ico"
    icon.write_bytes(b"ico")
    out = shortcuts.create_shortcut(
        tmp_path / "OpenUltron.lnk",
        tmp_path / "Start Ultron.cmd",
        tmp_path,
        icon=icon,
    )
    assert out == tmp_path / "OpenUltron.lnk"
    cmd = seen[0][0]
    script = cmd[-1]
    assert "WScript.Shell" in script
    assert "CreateShortcut" in script
    assert str(tmp_path / "OpenUltron.lnk") in script
    assert str(tmp_path / "Start Ultron.cmd") in script
    assert "IconLocation" in script
    assert seen[0][1]["timeout"] == 30


def test_create_shortcut_raises_with_powershell_error(monkeypatch, tmp_path):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, "", "Access denied")

    monkeypatch.setattr(shortcuts.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="Access denied"):
        shortcuts.create_shortcut(
            tmp_path / "a.lnk", tmp_path / "Start Ultron.cmd", tmp_path
        )


def test_create_windows_shortcuts_creates_both(monkeypatch, tmp_path):
    (tmp_path / "Start Ultron.cmd").write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    monkeypatch.setenv("ULTRON_START_MENU_DIR", str(tmp_path / "Menu"))
    monkeypatch.setattr(
        shortcuts.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    created = shortcuts.create_windows_shortcuts(repo_root=tmp_path)
    assert set(created) == {"desktop", "start_menu"}
    assert created["desktop"].endswith("OpenUltron.lnk")
    assert created["start_menu"].endswith("OpenUltron.lnk")


def test_create_windows_shortcuts_requires_start_cmd(monkeypatch, tmp_path):
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    with pytest.raises(RuntimeError, match="Start Ultron.cmd not found"):
        shortcuts.create_windows_shortcuts(repo_root=tmp_path)


def test_main_dry_run_prints_paths(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    monkeypatch.setenv("ULTRON_START_MENU_DIR", str(tmp_path / "Menu"))
    assert shortcuts.main(["--print"]) == 0
    out = capsys.readouterr().out
    assert "Desktop shortcut would be" in out
    assert "Start Menu shortcut would be" in out
    assert "OpenUltron.lnk" in out


def test_main_creates_shortcuts(monkeypatch, tmp_path, capsys):
    (tmp_path / "Start Ultron.cmd").write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setattr(shortcuts, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    monkeypatch.setenv("ULTRON_START_MENU_DIR", str(tmp_path / "Menu"))
    monkeypatch.setattr(
        shortcuts.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    assert shortcuts.main(["--desktop", "--start-menu"]) == 0
    out = capsys.readouterr().out
    assert "[OK] Desktop shortcut:" in out
    assert "[OK] Start Menu shortcut:" in out


def test_main_reports_failure(monkeypatch, tmp_path, capsys):
    (tmp_path / "Start Ultron.cmd").write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setattr(shortcuts, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    monkeypatch.setenv("ULTRON_START_MENU_DIR", str(tmp_path / "Menu"))

    def fail(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "boom")

    monkeypatch.setattr(shortcuts.subprocess, "run", fail)
    assert shortcuts.main(["--desktop"]) == 1
    assert "[X] Couldn't create shortcuts" in capsys.readouterr().out


def test_launcher_shortcuts_flag_calls_shortcuts(monkeypatch):
    calls = []
    monkeypatch.setattr(
        shortcuts, "main", lambda argv=None: (calls.append(argv), 0)[1]
    )
    assert launcher.main(["--shortcuts"]) == 0
    assert calls == [["--desktop", "--start-menu"]]


def test_create_shortcut_rejects_non_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(shortcuts.os, "name", "posix")
    with pytest.raises(RuntimeError, match="only supported on Windows"):
        shortcuts.create_shortcut(
            tmp_path / "a.lnk", tmp_path / "Start Ultron.cmd", tmp_path
        )


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")
def test_create_shortcut_for_real_on_windows(tmp_path):
    """End-to-end: PowerShell WScript.Shell really writes a .lnk file."""
    target = tmp_path / "Start Ultron.cmd"
    target.write_text("@echo off\n", encoding="utf-8")
    lnk = tmp_path / "OpenUltron test.lnk"
    out = shortcuts.create_shortcut(lnk, target, tmp_path, tmp_path / "nope.ico")
    assert out.exists() and out.stat().st_size > 0
