"""Platform temp-directory discovery for PC temp cleanup."""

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

    assert tmpdir in pc_control._temp_dirs()


def test_linux_temp_dirs_fall_back_to_tmp(monkeypatch, tmp_path):
    """A portable temp fallback is included on Linux."""
    monkeypatch.setattr(pc_control.sys, "platform", "linux")
    monkeypatch.delenv("TMPDIR", raising=False)
    monkeypatch.delenv("TMP", raising=False)
    monkeypatch.delenv("TEMP", raising=False)

    system_tmp = tmp_path / "tmp"
    system_tmp.mkdir()
    monkeypatch.setattr(pc_control.tempfile, "gettempdir", lambda: str(system_tmp))

    assert system_tmp in pc_control._temp_dirs()


def test_windows_empty_temp_skips_current_directory(monkeypatch):
    """An unset Windows TEMP must not become the current directory."""
    monkeypatch.setattr(pc_control.sys, "platform", "win32")
    monkeypatch.delenv("TEMP", raising=False)

    cwd = pc_control.Path.cwd().resolve()

    assert all(path.resolve() != cwd for path in pc_control._temp_dirs())


def test_tempfile_fallback_to_cwd_is_skipped(monkeypatch):
    """A tempfile fallback to cwd is never returned as a cleanup directory."""
    cwd = pc_control.Path.cwd()
    monkeypatch.setattr(pc_control.sys, "platform", "linux")
    monkeypatch.delenv("TMPDIR", raising=False)
    monkeypatch.delenv("TMP", raising=False)
    monkeypatch.delenv("TEMP", raising=False)
    monkeypatch.setattr(pc_control.tempfile, "gettempdir", lambda: str(cwd))

    assert cwd not in pc_control._temp_dirs()
