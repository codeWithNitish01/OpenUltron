"""Action proposals and the approval gate for the session copilot.

The copilot is propose-only by default. An :class:`ActionProposal` describes
what it would do to the target session; :class:`ApprovalGate` decides whether
it may. The gate never auto-approves:

- the default approver denies everything;
- an interactive CLI approver must answer yes for that one action;
- password/key material is denied regardless of who approves.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict

# Kinds the copilot knows how to execute. Anything else is denied.
ACTION_KINDS = frozenset({"type", "keys", "click", "mcp"})

# Text that must never reach a remote session, approved or not. Kept
# deliberately broad: a false positive only costs one manual step.
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"\b(password|passwd|passphrase|secret|token|api[_-]?key)\b\s*[:=]\s*\S+", re.I
    ),
    re.compile(r"\b(ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{10,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."),
)

# A value under a key named like a credential, e.g. {"password": "hunter2"}.
_SECRET_KEYS = frozenset(
    {
        "password",
        "passwd",
        "passphrase",
        "secret",
        "token",
        "api_key",
        "apikey",
        "private_key",
    }
)


def is_sensitive(text: str) -> bool:
    """True when *text* looks like a password, token or key material."""
    if not text:
        return False
    return any(pattern.search(text) for pattern in _SECRET_PATTERNS)


def _sensitive_payload(payload: Any) -> bool:
    if isinstance(payload, dict):
        for key, value in payload.items():
            if str(key).lower() in _SECRET_KEYS:
                return True
            if _sensitive_payload(value):
                return True
        return False
    if isinstance(payload, (list, tuple)):
        return any(_sensitive_payload(v) for v in payload)
    if isinstance(payload, str):
        return is_sensitive(payload)
    return False


def redact(text: str) -> str:
    """Mask anything that looks like a credential, for logs."""
    if not text:
        return text
    out = text
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


@dataclass(slots=True)
class ActionProposal:
    """Something the copilot wants to do in the target session.

    Attributes
    ----------
    kind:
        One of :data:`ACTION_KINDS` -- ``type`` text, ``keys`` (a key combo
        such as ``ctrl+c``), ``click`` (``payload`` holds ``x``/``y``), or
        ``mcp`` (``payload`` holds ``tool``/``arguments``).
    text:
        Text to type, or the key combo, depending on *kind*.
    description:
        Human-readable summary shown to the approver and written to the log.
    payload:
        Extra structured arguments for the action.
    """

    kind: str
    text: str = ""
    description: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)

    def summary(self) -> str:
        """One-line, redacted description for prompts and logs."""
        return redact(self.description or self.text or self.kind)


@dataclass(frozen=True, slots=True)
class ApprovalDecision:
    """Whether one action may run, and why not when it may not."""

    approved: bool
    reason: str = ""


Approver = Callable[[ActionProposal], bool]


def _deny(_proposal: ActionProposal) -> bool:
    return False


class ApprovalGate:
    """Per-action approval with a hard block on secrets.

    Parameters
    ----------
    approver:
        Called once per proposal; ``True`` means the user approved *that*
        action. Defaults to a function that always denies.
    """

    def __init__(self, approver: Approver | None = None) -> None:
        self._approver = approver or _deny

    def review(self, proposal: ActionProposal) -> ApprovalDecision:
        """Decide one proposal. Never raises."""
        if proposal.kind not in ACTION_KINDS:
            return ApprovalDecision(False, f"unknown action kind {proposal.kind!r}")
        if is_sensitive(proposal.text) or _sensitive_payload(proposal.payload):
            return ApprovalDecision(False, "refused: password or key material")
        try:
            approved = bool(self._approver(proposal))
        except Exception as exc:  # a broken approver must not act
            return ApprovalDecision(False, f"approver failed: {type(exc).__name__}")
        if not approved:
            return ApprovalDecision(False, "not approved")
        return ApprovalDecision(True, "approved")


__all__ = [
    "ACTION_KINDS",
    "ActionProposal",
    "ApprovalDecision",
    "ApprovalGate",
    "Approver",
    "is_sensitive",
    "redact",
]
