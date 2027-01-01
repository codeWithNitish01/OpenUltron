"""Voice privacy residuals: transcript content must not reach logs, and the
voiceprint (a biometric) must be stored owner-only.

Ambient speech is transcribed locally on every loud burst *before* the wake
word is checked, so logging that transcript persists bystanders' words in
``desktop.log``. Logs keep only shape metadata (length / word count).
"""

import logging
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from ultron import ultron_desktop, voice_id

SECRET_PHRASE = "the wifi password is hunter2example"


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def umask_022():
    old = os.umask(0o022)
    yield
    os.umask(old)


def test_burst_log_has_no_transcript_content(caplog):
    wake = SimpleNamespace(
        transcribe=lambda *_a, **_k: ([SimpleNamespace(text=SECRET_PHRASE)], None)
    )
    with caplog.at_level(logging.INFO):
        heard = ultron_desktop.Ears.burst_text(wake, np.zeros(1600, np.float32))
    assert heard.strip() == SECRET_PHRASE  # wake check still gets the text
    assert SECRET_PHRASE not in caplog.text
    assert "hunter2example" not in caplog.text
    assert f"{len(SECRET_PHRASE)} chars" in caplog.text


def test_heard_log_has_no_transcript_content(caplog, monkeypatch):
    app = SimpleNamespace(
        s={"pause_s": -1},
        set_state=lambda _state: None,
        mouth=SimpleNamespace(echo=lambda _t: False, say=lambda _t: None),
        brain=SimpleNamespace(ask=lambda _t: None),
        conversing=False,
    )
    stream = SimpleNamespace(read=lambda n: (np.zeros((n, 1), np.int16), False))
    stt = SimpleNamespace(
        transcribe=lambda *_a, **_k: ([SimpleNamespace(text=SECRET_PHRASE)], None)
    )
    monkeypatch.setattr(ultron_desktop, "owner_voice", lambda _audio: False)
    with caplog.at_level(logging.INFO):
        ultron_desktop.Ears(app)._hear(
            stream, stt, [np.zeros(1600, np.int16)], 0.0, False
        )
    assert SECRET_PHRASE not in caplog.text
    assert "hunter2example" not in caplog.text
    assert f"{len(SECRET_PHRASE)} chars" in caplog.text


def test_enroll_writes_voiceprint_owner_only_atomically(
    tmp_path, monkeypatch, umask_022
):
    print_dir = tmp_path / "voiceid"
    monkeypatch.setattr(voice_id, "DIR", print_dir)
    monkeypatch.setattr(voice_id, "PRINT", print_dir / "owner.npy")
    monkeypatch.setattr(
        voice_id, "embed", lambda _clip: np.array([3.0, 4.0], dtype=np.float64)
    )
    voice_id._owner.cache_clear()

    voice_id.enroll([np.zeros(1600, np.float32)])

    assert _mode(print_dir) == 0o700
    assert _mode(voice_id.PRINT) == 0o600
    assert np.allclose(np.load(voice_id.PRINT), [0.6, 0.8])
    # Atomic write leaves no temp file behind.
    assert [p.name for p in print_dir.iterdir()] == ["owner.npy"]

    # Re-enrolling replaces the print and keeps the tight mode.
    monkeypatch.setattr(
        voice_id, "embed", lambda _clip: np.array([0.0, 2.0], dtype=np.float64)
    )
    voice_id.enroll([np.zeros(1600, np.float32)])
    assert _mode(voice_id.PRINT) == 0o600
    assert np.allclose(np.load(voice_id.PRINT), [0.0, 1.0])
    assert [p.name for p in print_dir.iterdir()] == ["owner.npy"]

    # Deletion path: forget removes it (and reports honestly).
    assert voice_id.forget() is True
    assert not voice_id.PRINT.exists()
    assert voice_id.forget() is False
    voice_id._owner.cache_clear()


@pytest.mark.skipif(os.name != "posix", reason="symlink semantics")
def test_enroll_does_not_follow_a_symlinked_voiceprint(
    tmp_path, monkeypatch, umask_022
):
    print_dir = tmp_path / "voiceid"
    print_dir.mkdir()
    target = tmp_path / "elsewhere.npy"
    target.write_bytes(b"keep me")
    (print_dir / "owner.npy").symlink_to(target)
    monkeypatch.setattr(voice_id, "DIR", print_dir)
    monkeypatch.setattr(voice_id, "PRINT", print_dir / "owner.npy")
    monkeypatch.setattr(
        voice_id, "embed", lambda _clip: np.array([1.0, 0.0], dtype=np.float64)
    )
    voice_id._owner.cache_clear()

    voice_id.enroll([np.zeros(1600, np.float32)])

    assert target.read_bytes() == b"keep me"  # symlink replaced, not followed
    assert not voice_id.PRINT.is_symlink()
    assert _mode(voice_id.PRINT) == 0o600
    voice_id._owner.cache_clear()


def test_legacy_loose_voiceprint_is_tightened_on_load(tmp_path, monkeypatch, umask_022):
    print_dir = tmp_path / "voiceid"
    print_dir.mkdir(mode=0o755)
    print_path = print_dir / "owner.npy"
    np.save(print_path, np.array([1.0, 0.0]))
    os.chmod(print_path, 0o644)
    monkeypatch.setattr(voice_id, "DIR", print_dir)
    monkeypatch.setattr(voice_id, "PRINT", print_path)
    voice_id._owner.cache_clear()

    assert voice_id._owner() is not None
    assert _mode(print_path) == 0o600
    assert _mode(print_dir) == 0o700
    voice_id._owner.cache_clear()


def test_hud_does_not_log_heard_text_and_discloses_cloud_wake_check():
    page = (
        Path(__file__).resolve().parents[1]
        / "frontend"
        / "src"
        / "pages"
        / "UltronPage.tsx"
    ).read_text(encoding="utf-8")
    # The browser console is a log too: length only, never the words.
    assert "console.info('[ultron] heard:', JSON.stringify(said))" not in page
    # With Instant (browser) ears the wake word is checked *after* cloud
    # transcription; the wake-word / hands-free settings must say so where
    # the user turns them on, not only in the ears picker.
    assert "before the wake-word check" in page
