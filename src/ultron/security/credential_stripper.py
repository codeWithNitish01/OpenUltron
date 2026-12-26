"""Redaction of the credential shapes that reach logs, reports and bundles.

The shapes live here rather than at each call site so that every caller — the log
formatter, the diagnostics report, the log bundle — removes the same things. A key that
one path strips and another does not is a key in a public issue.
"""

from __future__ import annotations

import re
from typing import List, Tuple

# (label, pattern). A pattern that keeps part of the shape readable — a URL's ``?key=``,
# a JSON field name and its closing quote — captures it as group 1 (before the marker)
# and group 2 (after it); those groups are put back around the marker.
_CREDENTIAL_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    # OpenAI and the providers that borrow its prefix (sk-ant-, sk-or-v1-, sk-proj-).
    ("api_key", re.compile(r"sk-[a-zA-Z0-9_-]{20,}")),
    # ElevenLabs, which uses an underscore: sk_ followed by 32 hex characters.
    ("elevenlabs_key", re.compile(r"\bsk_[a-zA-Z0-9]{20,}")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}")),
    ("nvidia_api_key", re.compile(r"\bnvapi-[0-9A-Za-z_-]{20,}")),
    ("groq_api_key", re.compile(r"\bgsk_[0-9A-Za-z]{20,}")),
    ("huggingface_token", re.compile(r"\bhf_[0-9A-Za-z]{20,}")),
    # Stripe's own prefixes, which do not fit `sk-[a-zA-Z0-9]` because the live/test
    # marker is followed by an underscore: sk_live_/sk_test_/rk_live_/pk_live_.
    ("stripe_key", re.compile(r"\b[rsp]k_(?:live|test)_[0-9A-Za-z]{10,}")),
    # A Telegram bot token is the bot id, a colon, and 35 characters of secret. The
    # `bot` prefix API URLs use (``/bot<id>:<secret>/getMe``) has to match too, so this
    # is not anchored on a word boundary on the left.
    ("telegram_bot_token", re.compile(r"(?:bot)?\d{8,10}:[A-Za-z0-9_-]{35}")),
    # `"api_key": "…"` — the field name and the closing quote stay, the value does not.
    # Any casing and any vendor prefix/suffix on the field name: `x-api-key`, `API_KEY`,
    # `api-key`, `X-Auth-Token` are the same shape in a header or a config dump.
    (
        "api_key",
        re.compile(
            r'("(?:[A-Za-z0-9]+[-_])*(?:api[-_]?key|apikey|auth[-_]?token|access[-_]?token)'
            r'"[ \t]*:[ \t]*")[^"]*(")',
            re.IGNORECASE,
        ),
    ),
    # `NAME_KEY=value` in an env dump or a shell history: the variable name says it is a
    # secret, and this is the form that most often gets pasted into a bug report.
    (
        "api_key",
        re.compile(
            r"(\b(?:[A-Z0-9]+_)*(?:API_?KEY|KEY|TOKEN|SECRET|PASSWORD|PASSWD)"
            r"\s*=\s*)(?!\[REDACTED)[^\s\"']+",
        ),
    ),
    # `?key=…` and `&key=…` in a URL, with or without the api_ prefix.
    ("api_key", re.compile(r"([?&](?:api_)?key=)[^&\s\"'<>\[\]]+")),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github_token", re.compile(r"ghp_[a-zA-Z0-9]{36}")),
    ("github_token", re.compile(r"gho_[a-zA-Z0-9]{36}")),
    ("slack_token", re.compile(r"xoxb-[0-9A-Za-z\-]+")),
    ("bearer_token", re.compile(r"Bearer\s+[a-zA-Z0-9_\-.]{20,}")),
    # Not a secret, but a name and a domain the user did not offer to publish.
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")),
]


def _restore(match: re.Match[str], marker: str) -> str:
    """*marker* with the context a rule chose to keep put back around it."""
    if not match.re.groups:
        return marker
    prefix = match.group(1) or ""
    suffix = match.group(2) or "" if match.re.groups >= 2 else ""
    return prefix + marker + suffix


class CredentialStripper:
    """Redacts credentials from text using compiled regex patterns."""

    def __init__(self) -> None:
        self._patterns = _CREDENTIAL_PATTERNS

    def strip(self, text: str) -> str:
        for label, pattern in self._patterns:
            marker = f"[REDACTED:{label}]"
            text = pattern.sub(
                lambda match, marker=marker: _restore(match, marker), text
            )
        return text


def wrap_tool_output(tool_name: str, content: str, success: bool = True) -> str:
    status = "success" if success else "error"
    header = f'<tool_result name="{tool_name}" status="{status}">'
    return f"{header}\n{content}\n</tool_result>"
