"""Language packs: the words and voices that differ per language, as data.

One JSON file per language in this folder (see README.md). English always loads
first; the other packs follow in alphabetical order, so the regular expressions built
here put English phrases before the rest.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

_DIR = Path(__file__).parent


@lru_cache(maxsize=1)
def packs() -> dict[str, dict[str, Any]]:
    """Every pack by language code, English first."""
    found = {}
    for path in sorted(_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        found[data["code"]] = data
    return {k: found[k] for k in sorted(found, key=lambda c: (c != "en", c))}


def get(code: str) -> dict[str, Any]:
    return packs()[code]


def phrases(kind: str) -> str:
    """The phrases of one kind from every pack a speaker has checked, as one
    regular-expression fragment: they decide what the user asked for or approved."""
    return "|".join(
        p[kind] for p in packs().values() if p.get("checked_by") and p.get(kind)
    )


def plain(text: str) -> str:
    """The text as the packs are written: every accent in one character (some apps and
    keyboards send a letter plus a mark, which looks the same) and single spaces.
    Anything compared with a pack's words goes through here first."""
    return " ".join(unicodedata.normalize("NFC", text).split())


@lru_cache(maxsize=8)
def guard(*kinds: str) -> re.Pattern[str]:
    """Matches a button or field named with one of these words in any pack's language.
    Checked or not: here a wrong word only makes Ultron ask once too often. Latin and
    Cyrillic words match as whole words ("Sil" is Turkish for delete, "Silver" isn't);
    the other scripts may have no spaces, so they match anywhere."""
    words = "|".join(p[k] for p in packs().values() for k in kinds if p.get(k))
    spaced = [w for w in words.split("|") if re.match("[a-zà-ỿа-ӿ]", w)]
    dense = [w for w in words.split("|") if w not in spaced]
    return re.compile(rf"\b({'|'.join(spaced)})(?!\w)|{'|'.join(dense)}", re.I)


def chosen(lang: str) -> dict[str, Any] | None:
    """The pack for a language setting like "de" or "de-DE", else None (English too)."""
    code = lang.strip().lower().split("-")[0]
    return packs().get(code) if code != "en" else None


def of_script(text: str) -> dict[str, Any] | None:
    """The pack whose own letters the text is written in. Kana before Han, and Ukrainian
    and Urdu letters before the Russian and Arabic ones they share the rest with."""
    order = sorted(packs().values(), key=lambda p: p["code"] in ("zh", "ru", "ar"))
    return next(
        (p for p in order if p["script"] and re.search(p["script"], text, re.I)), None
    )
