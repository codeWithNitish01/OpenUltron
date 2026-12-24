"""Whether a newer release exists, for the HUD's System card.

The check itself lives in ``ultron.cli._version_check`` so the CLI hint, the tray
and the HUD can never disagree about the answer. This module only turns it into
JSON, and holds it for a minute: the HUD polls every few seconds, and neither the
config file nor the release poll deserves that much attention.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import APIRouter, Request

_ANSWER_TTL_S = 60
_answer: dict[str, Any] = {}
_answered_at = 0.0
_lock = threading.Lock()


def update_state() -> dict[str, Any]:
    """The update state, asked of the CLI at most once a minute."""
    global _answered_at
    with _lock:
        if _answer and time.time() - _answered_at < _ANSWER_TTL_S:
            return dict(_answer)
        from ultron.cli._version_check import update_state as state

        try:
            fresh = state()
        except Exception:  # an update nudge is never worth a failed request
            fresh = {}
        # Even an empty answer is held: a poller must not retry in a tight loop.
        _answer.clear()
        _answer.update(fresh)
        _answered_at = time.time()
        return dict(_answer)


def create_update_router() -> APIRouter:
    router = APIRouter()

    @router.get("/v1/ultron/update")
    def ultron_update(request: Request) -> dict[str, Any]:
        from ultron.server.ultron_brain import _check

        _check(request)
        return update_state()

    return router
