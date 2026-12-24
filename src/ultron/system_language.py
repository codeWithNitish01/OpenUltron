"""The system's display language, for the parts that have not been told one."""

from __future__ import annotations

import locale
import sys

SUPPORTED = ("en", "hi", "pt")  # the languages the HUD offers


def system_language() -> str:
    """ "hi", "pt" or "en". A language Ultron does not have counts as English."""
    if sys.platform == "win32":
        import ctypes

        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        tag = locale.windows_locale.get(lcid, "")
    else:
        tag = locale.getlocale()[0] or ""
    code = tag.split("_")[0].lower()
    return code if code in SUPPORTED else "en"
