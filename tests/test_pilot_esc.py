"""Esc twice stops Pilot, even when both taps fell between two looks at the key."""

from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from ultron.server import pilot_mode as pm

HELD, TAPPED = 0x8000, 0x0001  # GetAsyncKeyState: down now, pressed since the last call


def stopped_by(monkeypatch, looks: list[int]) -> str:
    """What the watcher says after seeing these key states, one per look."""
    states = iter(looks)
    user32 = NS(GetAsyncKeyState=lambda _key: next(states, 0))
    monkeypatch.setattr(pm, "ctypes", NS(windll=NS(user32=user32)))
    stop = pm._Stop()
    time.sleep(0.025 * len(looks) + 0.4)
    stop.close()
    return stop.why


@pytest.mark.parametrize(
    "looks",
    [
        [0, 0, TAPPED, 0, TAPPED, 0],  # both taps fell between two looks
        [0, HELD | TAPPED, HELD, 0, HELD | TAPPED, HELD, 0],
    ],
)
def test_two_presses_stop(monkeypatch, looks):
    assert "Esc twice" in stopped_by(monkeypatch, looks)


@pytest.mark.parametrize(
    "looks",
    [
        [TAPPED, 0, TAPPED, 0],  # the first press was before this run
        [0, HELD | TAPPED, HELD, HELD, HELD, 0],  # one long press
    ],
)
def test_one_press_does_not(monkeypatch, looks):
    assert stopped_by(monkeypatch, looks) == ""
