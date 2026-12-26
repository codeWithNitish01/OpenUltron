"""Ultron's desktop app on a Mac. Nothing here opens a window."""

from __future__ import annotations

import plistlib
import sys
import time

import pytest

if sys.platform != "darwin":
    pytest.skip("macOS only", allow_module_level=True)
for _module in ("Quartz", "WebKit", "pystray"):
    pytest.importorskip(_module)

import Quartz as Q  # noqa: E402

from ultron import launcher, ultron_mac  # noqa: E402


def test_start_at_login_writes_and_removes_an_agent(monkeypatch, tmp_path):
    monkeypatch.setattr(ultron_mac.Path, "home", lambda: tmp_path)
    ultron_mac.set_autostart(True, tmp_path)
    agent = plistlib.loads(ultron_mac._agent().read_bytes())
    assert agent["ProgramArguments"][1:] == ["-m", "ultron.ultron_desktop"]
    assert agent["RunAtLoad"] and ultron_mac.autostart_on()
    ultron_mac.set_autostart(False, tmp_path)
    assert not ultron_mac.autostart_on()


def test_only_one_copy_runs(tmp_path):
    import subprocess

    lock = tmp_path / "desktop.lock"
    code = (
        "import sys; from pathlib import Path; from ultron import ultron_mac;"
        "print(ultron_mac.claim(Path(sys.argv[1])), flush=True); sys.stdin.read()"
    )
    first = subprocess.Popen(
        [sys.executable, "-c", code, str(lock)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert first.stdout.readline().strip() == "True"
        assert ultron_mac.claim(lock) is False
        assert int(lock.read_text()) == first.pid
    finally:
        first.communicate("")


def test_the_offline_voice_stops_when_told(monkeypatch):
    real = ultron_mac.subprocess.Popen
    monkeypatch.setattr(
        ultron_mac.subprocess, "Popen", lambda _cmd, **kw: real(["sleep", "20"], **kw)
    )
    began = time.time()
    ultron_mac.Say().speak("a long reply", lambda: time.time() - began < 0.3)
    assert time.time() - began < 3


def test_launcher_names_the_permissions_that_are_missing(monkeypatch):
    ApplicationServices = pytest.importorskip("ApplicationServices")

    monkeypatch.setattr(ApplicationServices, "AXIsProcessTrusted", lambda: False)
    monkeypatch.setattr(Q, "CGPreflightScreenCaptureAccess", lambda: True)
    text = "\n".join(launcher.mac_permissions())
    assert "Accessibility" in text and "Screen Recording" not in text
