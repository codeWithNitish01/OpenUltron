"""End a service when the Ultron tray that started it is gone.

The tray (``ultron_desktop``) starts the server and the window with
``ULTRON_PARENT_PID`` set to its own pid. If the tray ends in any way (Quit, Task
Manager, a crash), its services follow within a few seconds instead of staying
behind and holding Ultron's ports. Apps the user opened through Ultron are not
touched: only the service process itself exits.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)

ENV = "ULTRON_PARENT_PID"
EVERY_S = 2.0


def _created(pid: int) -> float | None:
    """When the process started, or None when there's no such process."""
    import psutil

    try:
        return psutil.Process(pid).create_time()
    except psutil.Error:
        return None


def parent_gone(pid: int, created: float | None) -> bool:
    """Gone, or the pid now belongs to another process (Windows reuses pids)."""
    now = _created(pid)
    return now is None or (created is not None and abs(now - created) > 1)


def watch_parent(on_exit: Callable[[], None] = lambda: None) -> threading.Thread | None:
    """When ULTRON_PARENT_PID is set, exit this process once that process is gone:
    *on_exit* runs first (to stop this service's own children), then os._exit(0).
    Without the variable (started by hand), nothing is watched."""
    raw = os.environ.get(ENV, "").strip()
    if not raw.isdigit():
        return None
    pid = int(raw)
    created = _created(pid)
    if created is None:  # already gone before we started watching
        logger.warning("The Ultron tray (pid %d) isn't running; exiting", pid)
        _leave(on_exit)
        return None

    def run() -> None:
        """Check every EVERY_S seconds; leave once the parent is gone."""
        while True:
            time.sleep(EVERY_S)
            if parent_gone(pid, created):
                logger.warning("The Ultron tray (pid %d) has ended; exiting", pid)
                _leave(on_exit)
                return

    thread = threading.Thread(target=run, daemon=True, name="ultron-parent-watch")
    thread.start()
    return thread


def _leave(on_exit: Callable[[], None]) -> None:
    try:
        on_exit()
    except Exception:
        logger.exception("Cleaning up before exit failed")
    os._exit(0)
