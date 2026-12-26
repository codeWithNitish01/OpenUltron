"""Window filtering for the session copilot, on fake window lists."""

from __future__ import annotations

from ultron.session_copilot.window_target import (
    WindowInfo,
    filter_windows,
    select_target,
)

WINDOWS = [
    WindowInfo(1, "RustDesk - bash@devbox", "RustDesk.exe"),
    WindowInfo(2, "TeamViewer - Remote Control", "TeamViewer.exe"),
    WindowInfo(3, "Ultron", "python.exe"),
    WindowInfo(4, "rustdesk settings", "RustDesk.exe"),
]


class TestFilterWindows:
    def test_empty_filters_return_everything_in_order(self):
        assert filter_windows(WINDOWS) == WINDOWS

    def test_title_is_case_insensitive_substring(self):
        got = filter_windows(WINDOWS, title="rustdesk")
        assert [w.handle for w in got] == [1, 4]

    def test_process_name_ignores_exe_and_case(self):
        got = filter_windows(WINDOWS, process="teamviewer")
        assert [w.handle for w in got] == [2]
        assert filter_windows(WINDOWS, process="TeamViewer.EXE") == got

    def test_both_filters_must_match(self):
        got = filter_windows(WINDOWS, title="bash", process="rustdesk")
        assert [w.handle for w in got] == [1]
        assert filter_windows(WINDOWS, title="bash", process="teamviewer") == []

    def test_no_match_is_empty(self):
        assert filter_windows(WINDOWS, title="nothing here") == []


class TestSelectTarget:
    def test_picks_front_most_match(self):
        got = select_target(WINDOWS, title="rustdesk")
        assert got is not None and got.handle == 1

    def test_process_only(self):
        got = select_target(WINDOWS, process="teamviewer")
        assert got is not None and got.handle == 2

    def test_refuses_without_any_filter(self):
        assert select_target(WINDOWS) is None

    def test_none_when_nothing_matches(self):
        assert select_target(WINDOWS, title="missing") is None

    def test_process_name_property_strips_exe(self):
        assert WINDOWS[0].process_name == "rustdesk"
