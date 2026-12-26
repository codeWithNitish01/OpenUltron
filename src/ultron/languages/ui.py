"""Ultron's own sentences in the user's language ("I'm about to close Notepad…").

The code writes and compares them in English: the brain, Pilot mode, the approval check
and the action log all work on the English text. `say` translates one only as it leaves
for the window, so a translation can never change what gets approved or done.

One file per language in ui/. Each sentence is written as in the code, with {names}
where values go. Button, app and file names pass through unchanged and in the same
order; only a {NAME} in capitals is itself a word to translate, from "words".
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_DIR = Path(__file__).parent / "ui"
_VALUE = re.compile(r"\{(\w+)\}")


def _pattern(sentence: str) -> re.Pattern[str]:
    out, seen = "", set()
    for i, part in enumerate(_VALUE.split(sentence)):
        if i % 2 == 0:
            out += re.escape(part)
        elif part in seen:
            out += f"(?P={part})"
        else:
            seen.add(part)
            out += f"(?P<{part}>.+?)"
    return re.compile(out, re.S)


@lru_cache(maxsize=8)
def _load(code: str) -> tuple[dict[str, Any], list[tuple[re.Pattern[str], str]]]:
    path = _DIR / f"{code}.json"
    if not re.fullmatch(r"[a-z]{2,3}", code) or not path.is_file():
        return {"words": {}, "sentences": {}, "tools": {}}, []
    data = json.loads(path.read_text(encoding="utf-8"))
    # The most specific first: "… in the Ultron browser." before "… in {window}."
    order = sorted(
        data["sentences"].items(), key=lambda kv: -len(_VALUE.sub("", kv[0]))
    )
    return data, [(_pattern(en), out) for en, out in order]


def _code(lang: str) -> str:
    return lang.strip().lower().split("-")[0]


def say(text: str, lang: str) -> str:
    """One of Ultron's own sentences in `lang` ("es" or "es-CO"). Anything else, such as
    the model's words or a language without a file, comes back as it is."""
    data, sentences = _load(_code(lang))
    body = text.strip()
    if not sentences or not body:
        return text
    for pattern, out in sentences:
        if m := pattern.fullmatch(body):
            values = {
                k: data["words"].get(v, v) if k.isupper() else v
                for k, v in m.groupdict().items()
            }
            done = _VALUE.sub(lambda v: values[v[1]], out)
            return text.replace(body, done, 1)
    return text


def tool(name: str, lang: str) -> tuple[str, str] | None:
    """A tool's (name, description) for people. The model reads the English one."""
    found = _load(_code(lang))[0]["tools"].get(name)
    return (found[0], found[1]) if found else None
