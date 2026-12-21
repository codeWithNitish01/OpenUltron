"""Services end when the Ultron tray that started them is gone."""

from __future__ import annotations

import pytest

from ultron import parent_watch


@pytest.fixture
def recorded_exit_codes(monkeypatch):
    """os._exit is recorded, not run; the watch thread runs inline."""
    calls = []
    monkeypatch.setattr(parent_watch.os, "_exit", calls.append)
    monkeypatch.setattr(parent_watch.time, "sleep", lambda s: None)

    class Inline:
        def __init__(self, target, **kw):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(parent_watch.threading, "Thread", Inline)
    return calls


def test_nothing_is_watched_without_the_variable(monkeypatch, recorded_exit_codes):
    monkeypatch.delenv(parent_watch.ENV, raising=False)
    assert parent_watch.watch_parent() is None
    assert recorded_exit_codes == []


def test_exits_when_the_tray_is_gone(monkeypatch, recorded_exit_codes):
    monkeypatch.setenv(parent_watch.ENV, "4242")
    parent_start_times = iter([100.0, 100.0, None])  # alive at start, alive, then gone
    monkeypatch.setattr(parent_watch, "_created", lambda pid: next(parent_start_times))
    cleaned = []
    parent_watch.watch_parent(lambda: cleaned.append(1))
    assert cleaned == [1] and recorded_exit_codes == [0]


def test_a_reused_pid_counts_as_gone(monkeypatch, recorded_exit_codes):
    monkeypatch.setenv(parent_watch.ENV, "4242")
    parent_start_times = iter([100.0, 900.0])  # same pid, another process
    monkeypatch.setattr(parent_watch, "_created", lambda pid: next(parent_start_times))
    parent_watch.watch_parent()
    assert recorded_exit_codes == [0]


def test_a_tray_already_gone_ends_the_service_at_once(monkeypatch, recorded_exit_codes):
    monkeypatch.setenv(parent_watch.ENV, "4242")
    monkeypatch.setattr(parent_watch, "_created", lambda pid: None)
    parent_watch.watch_parent()
    assert recorded_exit_codes == [0]


def test_cleanup_errors_dont_stop_the_exit(monkeypatch, recorded_exit_codes):
    monkeypatch.setenv(parent_watch.ENV, "4242")
    monkeypatch.setattr(parent_watch, "_created", lambda pid: None)

    def boom():
        raise RuntimeError("npm is stuck")

    parent_watch.watch_parent(boom)
    assert recorded_exit_codes == [0]
