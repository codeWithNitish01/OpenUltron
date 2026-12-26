"""Removal of the user's own words from anything that is about to leave the machine.

``ultron_desktop`` logs what the microphone heard — ``Heard: …`` after a full
transcription, ``Burst: …`` for the short wake-word check — which is the whole point of
a debug log and a privacy problem the moment that log is pasted into an issue. The words
can be anything said in the room, and nobody consents to publishing their kitchen.

The lines are removed rather than redacted: their surrounding context (timestamps, the
"Ears ready" before them) still says what happened, and a partial quote is no safer than
the full one.
"""

from __future__ import annotations

import re
from typing import Iterable

# The two places the desktop app writes transcribed speech. They are matched anywhere in
# the line so a log prefix ("… INFO ultron_desktop: Heard: …") does not hide them, and
# so a rotated or hand-merged file behaves the same as a live one.
_SPOKEN = re.compile(r"\b(?:Heard|Burst):", re.IGNORECASE)


def is_spoken(line: str) -> bool:
    """True for a log line that carries what the microphone heard."""
    return bool(_SPOKEN.search(line))


def without_spoken_lines(rows: Iterable[str]) -> tuple[list[str], int]:
    """The rows with the speech lines dropped, and how many were dropped."""
    kept: list[str] = []
    dropped = 0
    for row in rows:
        if is_spoken(row):
            dropped += 1
        else:
            kept.append(row)
    return kept, dropped


def strip_spoken_text(text: str) -> str:
    """*text* with every speech line gone, keeping its line ending."""
    kept, dropped = without_spoken_lines(text.splitlines())
    if not dropped:
        return text
    return "\n".join(kept) + ("\n" if text.endswith("\n") else "")
