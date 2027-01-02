"""A minimised Store app also leaves an empty, cloaked window: never pick that one."""

import types

import pytest

pytest.importorskip("uiautomation")

from ultron.server import desktop_control  # noqa: E402

SHELL, FRAME = 11, 22
CLASSES = {SHELL: "Windows.UI.Core.CoreWindow", FRAME: "ApplicationFrameWindow"}
PROGRAMS = {SHELL: "SystemSettings.exe", FRAME: "ApplicationFrameHost.exe"}


class _User32:
    """Both windows are titled "Settings"; the empty one comes first."""

    def EnumWindows(self, each, _lp):
        for hwnd in (SHELL, FRAME):
            if not each(hwnd, 0):
                break

    def GetForegroundWindow(self):
        return 0

    def IsWindowVisible(self, hwnd):
        return True

    def GetWindowTextLengthW(self, hwnd):
        return len("Settings")

    def GetWindowTextW(self, hwnd, buf, n):
        buf.value = "Settings"

    def GetClassNameW(self, hwnd, buf, n):
        buf.value = CLASSES[hwnd]

    def GetWindowThreadProcessId(self, hwnd, pid):
        pid._obj.value = getattr(hwnd, "value", hwnd)

    def FindWindowExW(self, parent, _after, _kind, _title):
        return 0 if parent else SHELL  # minimised: no longer inside its frame


@pytest.mark.parametrize("cloaked, picked", [(2, FRAME), (0, SHELL)])
def test_empty_window_of_a_minimised_app_is_skipped(monkeypatch, cloaked, picked):
    def attribute(_hwnd, _which, value, _size):
        value._obj.value = cloaked

    monkeypatch.setattr(desktop_control, "_user32", _User32())
    monkeypatch.setattr(
        desktop_control.ctypes.windll.dwmapi,
        "DwmGetWindowAttribute",
        attribute,
        raising=False,
    )
    monkeypatch.setattr(desktop_control, "_automated", lambda pid: False)
    monkeypatch.setattr(desktop_control, "_HWNDS", {})
    monkeypatch.setattr(
        desktop_control.psutil,
        "Process",
        lambda pid: types.SimpleNamespace(name=lambda: PROGRAMS[pid]),
    )
    assert desktop_control._find_hwnd("settings", "systemsettings") == picked


@pytest.mark.parametrize("inside", [True, False])
@pytest.mark.parametrize("found, picked", [(33, FRAME), (44, None), (0, None)])
def test_store_app_is_found_when_windows_translates_its_title(
    monkeypatch, inside, found, picked
):
    """French Windows titles it "Calculatrice"; only its process says Calculator."""

    class French(_User32):
        def EnumWindows(self, each, _lp):
            each(FRAME, 0)

        def GetWindowTextLengthW(self, hwnd):
            return len("Calculatrice")

        def GetWindowTextW(self, hwnd, buf, n):
            buf.value = "Calculatrice"

        def FindWindowExW(self, parent, _after, _kind, title):
            return found if bool(parent) == inside else 0

    def process(pid):
        if pid == 44:  # closed in the meantime
            raise desktop_control.psutil.NoSuchProcess(pid)
        name = {**PROGRAMS, 33: "CalculatorApp.exe"}[pid]
        return types.SimpleNamespace(name=lambda: name)

    monkeypatch.setattr(desktop_control, "_user32", French())
    monkeypatch.setattr(desktop_control, "_automated", lambda pid: False)
    monkeypatch.setattr(desktop_control, "_HWNDS", {})
    monkeypatch.setattr(desktop_control.psutil, "Process", process)
    assert desktop_control._find_hwnd("calculator", "calculatorapp") == picked
    assert desktop_control.app_window("Calculator") == picked
