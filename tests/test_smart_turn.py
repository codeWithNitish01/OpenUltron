"""The desktop ears wait while you think mid-sentence, and only then (Smart Turn)."""

from concurrent.futures import Future
from types import SimpleNamespace

import numpy as np
import pytest

from ultron import smart_turn, ultron_desktop, voice_id


def _seconds_waited(monkeypatch, says, talk_s=2.0, resume_s=None):
    """Talk, go quiet, and return how long _hear stayed listening after the last word.
    says(silence so far) is the model's answer; None means there is no model."""
    now, end = [1000.0], []
    talk_end = 1000.0 + talk_s

    def read(n):
        now[0] += n / ultron_desktop.SR
        t = now[0] - talk_end
        loud = t <= 0 or (resume_s is not None and resume_s <= t < resume_s + 1)
        return np.full((n, 1), 3000 if loud else 0, np.int16), False

    def submit(fn, audio):
        f = Future()
        try:
            f.set_result(fn(audio))
        except Exception as exc:
            f.set_exception(exc)
        return f

    def transcribe(*_a, **_k):
        end.append(now[0])
        return [], None

    monkeypatch.setattr(
        ultron_desktop, "time", SimpleNamespace(time=lambda: now[0], sleep=lambda _: 0)
    )
    app = SimpleNamespace(s={"pause_s": 1.1}, set_state=lambda _s: None)
    ears = ultron_desktop.Ears(app)
    ears._asker = SimpleNamespace(submit=submit)
    if says:
        ears.turn = SimpleNamespace(finished=lambda _a: says(now[0] - talk_end))
    ears._hear(
        SimpleNamespace(read=read), SimpleNamespace(transcribe=transcribe), [], 0, False
    )
    return end[0] - talk_end


def test_waits_while_you_think_and_only_then(monkeypatch):
    def waited(*a, **k):
        return _seconds_waited(monkeypatch, *a, **k)

    pause = pytest.approx(1.1, abs=0.17)
    assert waited(None) == pause  # no model: exactly as before
    assert waited(lambda _q: True) == pause  # a finished sentence isn't held up
    assert waited(lambda _q: False) == pytest.approx(2.5, abs=0.17)  # never for ever
    assert waited(lambda _q: False, talk_s=0.8) == pause  # "stop" is too short to judge
    assert waited(lambda _q: 1 / 0) == pause  # a broken model changes nothing
    # "Remind me to call..." 2 s "...Rahul": the end of the sentence is heard too.
    assert waited(lambda q: q > 2.5, resume_s=2.0) == pytest.approx(4.1, abs=0.17)


def test_without_the_model_ultron_goes_by_silence(monkeypatch):
    monkeypatch.setattr(voice_id, "fetch", lambda *_a: False)
    assert smart_turn.load() is None
