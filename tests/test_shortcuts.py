"""Windows Desktop / Start Menu shortcut creation (``ultron.shortcuts``)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path, PureWindowsPath

import pytest

from ultron import launcher, shortcuts


@pytest.fixture(autouse=True)
def _clear_folder_cache():
    """``_windows_folders()`` memoises one PowerShell call per process."""
    shortcuts._FOLDERS = None
    yield
    shortcuts._FOLDERS = None


def test_desktop_and_start_menu_dirs_honour_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    monkeypatch.setenv("ULTRON_START_MENU_DIR", str(tmp_path / "Menu"))
    assert shortcuts.desktop_dir() == tmp_path / "Desk"
    assert shortcuts.start_menu_dir() == tmp_path / "Menu"


def _win(path) -> PureWindowsPath:
    """Compare Windows paths as Windows would; the tests themselves run on Linux."""
    return PureWindowsPath(str(path))


def _fake_folders(monkeypatch, stdout, returncode=0):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, returncode, stdout, "boom")

    monkeypatch.setattr(shortcuts.subprocess, "run", fake_run)
    return calls


WINDOWS_DESKTOP = r"C:\Users\me\OneDrive\Desktop"
WINDOWS_PROGRAMS = r"C:\Users\me\AppData\Roaming\Microsoft\Windows\Start Menu\Programs"


def test_desktop_and_start_menu_use_the_folders_windows_reports(monkeypatch):
    # OneDrive backup moves the Desktop to OneDrive\Desktop, where an existing
    # Path.home()/"Desktop" shortcut would be one the user never sees.
    calls = _fake_folders(monkeypatch, f"{WINDOWS_DESKTOP}|{WINDOWS_PROGRAMS}\r\n")
    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
    monkeypatch.delenv("ULTRON_DESKTOP_DIR", raising=False)
    monkeypatch.delenv("ULTRON_START_MENU_DIR", raising=False)
    assert _win(shortcuts.desktop_dir()) == PureWindowsPath(WINDOWS_DESKTOP)
    assert _win(shortcuts.start_menu_dir()) == PureWindowsPath(WINDOWS_PROGRAMS)
    assert "[Environment]::GetFolderPath('Desktop')" in calls[0][-1]
    # One PowerShell call for both folders; the second lookup reuses it.
    assert len(calls) == 1


def test_env_override_beats_the_windows_lookup(monkeypatch, tmp_path):
    calls = _fake_folders(monkeypatch, f"{WINDOWS_DESKTOP}|{WINDOWS_PROGRAMS}")
    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    monkeypatch.setenv("ULTRON_START_MENU_DIR", str(tmp_path / "Menu"))
    assert shortcuts.desktop_dir() == tmp_path / "Desk"
    assert shortcuts.start_menu_dir() == tmp_path / "Menu"
    assert calls == []


@pytest.mark.parametrize("stdout, returncode", [("", 1), ("", 0)])
def test_folder_lookup_falls_back_when_powershell_cannot_answer(
    monkeypatch, stdout, returncode
):
    _fake_folders(monkeypatch, stdout, returncode)
    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
    monkeypatch.delenv("ULTRON_DESKTOP_DIR", raising=False)
    monkeypatch.delenv("ULTRON_START_MENU_DIR", raising=False)
    monkeypatch.setenv("APPDATA", r"C:\Users\me\AppData\Roaming")
    assert shortcuts.desktop_dir() == Path.home() / "Desktop"
    assert _win(shortcuts.start_menu_dir()) == PureWindowsPath(
        r"C:\Users\me\AppData\Roaming" + "\\Microsoft\\Windows\\Start Menu\\Programs"
    )


def test_a_half_answered_lookup_uses_what_windows_gave(monkeypatch):
    _fake_folders(monkeypatch, WINDOWS_DESKTOP)
    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
    monkeypatch.delenv("ULTRON_DESKTOP_DIR", raising=False)
    monkeypatch.delenv("ULTRON_START_MENU_DIR", raising=False)
    monkeypatch.setenv("APPDATA", r"C:\Users\me\AppData\Roaming")
    assert _win(shortcuts.desktop_dir()) == PureWindowsPath(WINDOWS_DESKTOP)
    assert shortcuts.start_menu_dir().name == "Programs"


def test_folder_lookup_survives_powershell_being_absent(monkeypatch):
    def missing(cmd, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "powershell")

    monkeypatch.setattr(shortcuts.subprocess, "run", missing)
    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
    monkeypatch.delenv("ULTRON_DESKTOP_DIR", raising=False)
    assert shortcuts.desktop_dir() == Path.home() / "Desktop"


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

    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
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

    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
    monkeypatch.setattr(shortcuts.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="Access denied"):
        shortcuts.create_shortcut(
            tmp_path / "a.lnk", tmp_path / "Start Ultron.cmd", tmp_path
        )


def test_create_windows_shortcuts_creates_both(monkeypatch, tmp_path):
    (tmp_path / "Start Ultron.cmd").write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setenv("ULTRON_DESKTOP_DIR", str(tmp_path / "Desk"))
    monkeypatch.setenv("ULTRON_START_MENU_DIR", str(tmp_path / "Menu"))
    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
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
    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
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

    monkeypatch.setattr(shortcuts, "_on_windows", lambda: True)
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
    monkeypatch.setattr(shortcuts, "_on_windows", lambda: False)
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
