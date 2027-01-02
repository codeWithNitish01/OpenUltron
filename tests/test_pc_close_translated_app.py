"""Windows translates app names: "close Bloc-notes" has to find notepad.exe."""

import types

import pytest

pytest.importorskip("uiautomation")

from ultron.server import desktop_control, pc_control  # noqa: E402

FRAME = "ApplicationFrameHost.exe"
# window -> (title, program); 90 is the Store app inside frame 3, 91 has closed
WINDOWS = {
    1: ("Bloc-notes : raccourcis - Google Chrome", "chrome.exe"),
    2: ("Sans titre – Bloc-notes", "Notepad.exe"),
    3: ("Calculatrice", FRAME),
    4: ("Paramètres", FRAME),
    5: ("Agenda", "msedge.exe"),
    6: ("Photos", FRAME),
}
PROGRAMS = {**{h: exe for h, (_, exe) in WINDOWS.items()}, 90: "CalculatorApp.exe"}
INSIDE = {3: 90, 6: 91}


class _User32:
    def EnumWindows(self, each, _lp):
        for hwnd in WINDOWS:
            each(hwnd, 0)

    def GetForegroundWindow(self):
        return 0

    def IsWindowVisible(self, hwnd):
        return True

    def GetWindowTextLengthW(self, hwnd):
        return len(WINDOWS[hwnd][0])

    def GetWindowTextW(self, hwnd, buf, n):
        buf.value = WINDOWS[hwnd][0]

    def GetWindowThreadProcessId(self, hwnd, pid):
        pid._obj.value = getattr(hwnd, "value", hwnd)

    def FindWindowExW(self, parent, _after, _kind, _title):
        return INSIDE.get(parent.value, 0) if parent else 0


def _process(pid):
    if pid not in PROGRAMS:
        raise pc_control.psutil.NoSuchProcess(pid)
    return types.SimpleNamespace(name=lambda: PROGRAMS[pid])


@pytest.fixture(autouse=True)
def french(monkeypatch):
    monkeypatch.setattr(desktop_control, "_user32", _User32())
    monkeypatch.setattr(desktop_control, "_automated", lambda pid: False)
    monkeypatch.setattr(desktop_control, "_suspended_shell", lambda hwnd: False)
    monkeypatch.setattr(desktop_control, "_HWNDS", {})
    monkeypatch.setattr(desktop_control.psutil, "Process", _process)
    monkeypatch.setattr(
        pc_control.psutil,
        "process_iter",
        lambda _fields: [
            types.SimpleNamespace(info={"name": name, "username": "me"})
            for name in PROGRAMS.values()
        ],
    )


@pytest.mark.parametrize(
    "said, program",
    [("Bloc-notes", "Notepad"), ("Calculatrice", "CalculatorApp")],
)
def test_the_question_and_the_yes_name_the_program(said, program):
    asked = pc_control.run("close_app", {"name": said}, "")
    assert asked["confirm"].startswith(f"I'm about to close {program} (1 process).")
    assert asked["args"] == {"name": program}


@pytest.mark.parametrize(
    "said",
    ["Paramètres", "Photos", "Agenda", "raccourcis", "Word"],
    ids=["no app inside", "app gone", "browser", "part of a title", "not open"],
)
def test_nothing_else_is_closed(said):
    assert "isn't running" in pc_control.run("close_app", {"name": said}, "")


def test_only_windows_has_these_names(monkeypatch):
    monkeypatch.delattr(desktop_control, "program_titled")
    assert pc_control._program_titled("Bloc-notes") == ""
