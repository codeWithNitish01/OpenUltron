"""Shared inbound-mail trust checks for the email/Gmail channel adapters.

An inbox is not a chat with the owner: anyone on the internet can put a
message in it, and the ``From`` header is sender-chosen text. Dispatching
every unread body to the agent therefore hands strangers an owner-privilege
prompt (classic email prompt injection) plus an auto-reply. Both adapters
gate dispatch through :func:`inbound_email_allowed` so they cannot drift.

The allowlist keys on the parsed addr-spec of the single ``From`` mailbox,
never the display name (``owner@example.com <evil@attacker.example>`` is
the attacker). When the receiving provider stamped an
``Authentication-Results`` header reporting ``dmarc=fail``, even an
allowlisted address is dropped: that is exactly the spoofed-owner case.
"""

from __future__ import annotations

import re
from email.header import decode_header
from email.utils import getaddresses
from typing import Iterable, Optional, Union

# Outbound mail from these adapters carries this header; inbound mail
# carrying it is our own reply echoing back and is never dispatched
# (reply-loop guard).
LOOP_HEADER = "X-Ultron-Channel"

# A dispatched body becomes an agent prompt; cap it so a multi-megabyte
# message cannot blow up the context / token budget.
MAX_BODY_CHARS = 50_000

_DMARC_FAIL = re.compile(r"\bdmarc\s*=\s*fail\b", re.IGNORECASE)
_SPLIT = re.compile(r"[,;\s]+")


def _decode(value: object) -> str:
    """Decode a possibly RFC 2047-encoded header value to plain text."""
    if not value:
        return ""
    out = []
    for part, enc in decode_header(str(value)):
        if isinstance(part, bytes):
            try:
                out.append(part.decode(enc or "utf-8", errors="replace"))
            except (LookupError, ValueError):
                out.append(part.decode("utf-8", errors="replace"))
        else:
            out.append(part)
    return "".join(out)


def sender_address(from_header: object) -> str:
    """Return the lowercased addr-spec of a single-mailbox ``From`` header.

    Returns ``""`` when the header is missing, unparseable, or names more
    than one mailbox (ambiguous provenance is not trusted).
    """
    addresses = [addr for _, addr in getaddresses([_decode(from_header)]) if addr]
    if len(addresses) != 1:
        return ""
    address = addresses[0].strip().lower()
    return address if "@" in address else ""


def parse_allowed_senders(
    raw: Optional[Union[str, Iterable[str]]],
) -> frozenset:
    """Parse an allowlist setting into a frozenset of lowercase addresses.

    Accepts a comma/semicolon/whitespace separated string or an iterable;
    entries may be bare addresses, ``Name <address>`` mailboxes, or ``*``
    (explicit allow-anyone opt-out).
    """
    if not raw:
        return frozenset()
    entries = _SPLIT.split(raw) if isinstance(raw, str) else list(raw)
    allowed = set()
    for entry in entries:
        entry = str(entry).strip()
        if not entry:
            continue
        if entry == "*":
            allowed.add("*")
            continue
        address = sender_address(entry) or (
            entry.lower() if "@" in entry and "<" not in entry else ""
        )
        if address:
            allowed.add(address)
    return frozenset(allowed)


def inbound_email_allowed(
    from_header: object,
    allowed: frozenset,
    *,
    auth_results: object = "",
) -> bool:
    """Return whether inbound mail may be dispatched to the agent.

    ``allowed`` is the resolved allowlist; empty means nobody (callers
    resolve the owner default / explicit ``*`` before calling). A provider
    ``dmarc=fail`` verdict overrides an allowlist match.
    """
    if "*" in allowed:
        return True
    address = sender_address(from_header)
    if not address or address not in allowed:
        return False
    if auth_results and _DMARC_FAIL.search(str(auth_results)):
        return False
    return True


def cap_body(text: str) -> str:
    """Truncate a dispatched body to :data:`MAX_BODY_CHARS` with a marker."""
    if len(text) <= MAX_BODY_CHARS:
        return text
    return text[:MAX_BODY_CHARS] + "\n[truncated: message body exceeded size limit]"


__all__ = [
    "LOOP_HEADER",
    "MAX_BODY_CHARS",
    "cap_body",
    "inbound_email_allowed",
    "parse_allowed_senders",
    "sender_address",
]
