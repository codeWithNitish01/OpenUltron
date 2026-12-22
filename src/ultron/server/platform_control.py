"""Platform selection for PC/desktop control backends.

Windows keeps the original modules untouched; Linux (Debian/KDE/X11)
gets the linux_* backends. Desktop control on Linux is explicit opt-in
only (review A3): ULTRON_ENABLE_DESKTOP_CONTROL=1, in addition to a
DISPLAY and xdotool -- it never enables itself.
"""

from __future__ import annotations

import os
import sys
from typing import Any

LINUX = sys.platform.startswith("linux")
WINDOWS = sys.platform == "win32"


def pc_module() -> Any:
    """Module exposing open_app/close_app/system_status/startup tools.

    Note: media/brightness/clipboard/lock names belong to
    assistant_tools (clipboard gate + untrusted marking, review C2);
    the Linux backend implements them but does not advertise them.
    """
    if LINUX:
        from ultron.server import linux_pc_control

        return linux_pc_control
    from ultron.server import pc_control

    return pc_control


def desktop_module() -> Any | None:
    """Module exposing desktop_elements/click/point/type/keys, or None."""
    if WINDOWS:
        from ultron.server import desktop_control

        return desktop_control
    if LINUX:
        from ultron.server import linux_desktop_control

        return linux_desktop_control
    return None


def desktop_available() -> bool:
    """True when Pilot-grade desktop control may run on this machine."""
    if WINDOWS:
        return True
    if LINUX:
        from ultron.server import linux_desktop_control

        # available() enforces opt-in + DISPLAY + xdotool (fail-closed).
        ok, _why = linux_desktop_control.available()
        return ok
    return False
