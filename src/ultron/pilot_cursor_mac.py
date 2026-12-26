"""Pilot's floating AI cursor on a Mac.

The clicks happen in the server, but macOS only draws windows from a program's main
thread, which the server is using. So the server starts this file as a small helper
and sends it desktop_control.CURSOR as one JSON line per frame; the helper draws it
with cursor_render, in a window that clicks go straight through. It ends when the
server does (its input closes).
"""

from __future__ import annotations

import collections
import json
import logging
import subprocess
import sys
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

BOX = (560, 240)  # the window, in points
TIP = (70, 60)  # where the dart's tip sits inside it


def feed(visible: Any) -> None:
    """The server's side: send the cursor's state while Pilot works."""
    from ultron.server import desktop_control as dc

    helper = subprocess.Popen(
        [sys.executable, "-m", "ultron.pilot_cursor_mac"],
        stdin=subprocess.PIPE,
        text=True,
    )
    shown = False
    try:
        while helper.poll() is None:
            now = visible()
            if now or shown:  # one last line hides it
                helper.stdin.write(json.dumps({**dc.CURSOR, "show": now}) + "\n")
                helper.stdin.flush()
            shown = now
            busy = now and dc.CURSOR["state"] in ("flying", "click", "thinking")
            time.sleep(1 / 60 if busy else 1 / 20)
    except OSError:
        logger.warning("Pilot cursor stopped", exc_info=True)


def frame(c: dict[str, Any], trail: Any, scale: float) -> Any:
    """One picture of the cursor in state *c* (*trail*: where its tip has been)."""
    from PIL import Image

    from ultron import cursor_render as cr

    now = time.time()
    x, y = c["x"], c["y"]
    if not trail or trail[-1] != (x, y):
        trail.append((x, y))
    elif len(trail) > 1:
        trail.popleft()  # still: the trail shrinks away
    ripple = (now - c["click_t"]) / 0.45
    ripple = ripple if 0 <= ripple <= 1 else -1.0
    state = "idle" if c["state"] == "click" and ripple < 0 else c["state"]
    target = c["target"]

    def inside(px: float, py: float) -> tuple[float, float]:
        return (px - x + TIP[0]) * scale, (py - y + TIP[1]) * scale

    img = Image.new(
        "RGBA", (round(BOX[0] * scale), round(BOX[1] * scale)), (0, 0, 0, 0)
    )
    cr.draw_overlay(
        img,
        scale,
        tip=inside(x, y),
        state=state,
        t=now,
        trail=[inside(*p) for p in list(trail)[:-1]],
        target=target and (*inside(*target[:2]), *inside(*target[2:])),
        lock=min(1.0, (now - c["target_t"]) / 0.25) if target else 0.0,
        ripple=ripple,
        label=c["label"],
        verb=c["verb"],
        step=c["step"],
        typed=c["typed"],
    )
    return img


def main() -> None:
    """The helper: a click-through window that follows the lines on stdin."""
    from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
    from PyObjCTools import AppHelper

    from ultron import mac_ui

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    win, view = mac_ui.panel(*BOX, level=mac_ui.TOPMOST, clicks=False)
    scale, height = mac_ui.screen_scale(), mac_ui.main_height()
    latest: dict[str, Any] = {"show": False}
    trail: collections.deque = collections.deque(maxlen=14)

    def read() -> None:
        for line in sys.stdin:
            latest.update(json.loads(line))
        AppHelper.callAfter(app.terminate_, None)  # the server is gone

    def draw() -> None:
        c = dict(latest)
        if not c["show"]:
            if win.isVisible():
                win.orderOut_(None)
                trail.clear()
            return
        with mac_ui.pool():
            view.setImage_(mac_ui.nsimage(frame(c, trail, scale), scale))
        win.setFrameOrigin_((c["x"] - TIP[0], height - (c["y"] - TIP[1]) - BOX[1]))
        if not win.isVisible():
            win.orderFrontRegardless()

    threading.Thread(target=read, daemon=True, name="cursor-feed").start()
    timer = mac_ui.every(1 / 60, draw)  # noqa: F841 - kept alive
    AppHelper.runEventLoop(installInterrupt=False)


if __name__ == "__main__":
    main()
