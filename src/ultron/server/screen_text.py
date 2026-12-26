"""Find words on a screenshot with the system's own OCR (nothing leaves the PC)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

_SCRIPT = Path(__file__).with_name("ocr.ps1")
_MAX_SIDE = 10000  # OcrEngine.MaxImageDimension
# Words that describe the kind of thing, not what is written on it.
_KIND = re.compile(
    r"^(the|a|an) | (button|link|tab|menu|menu item|text|label|option|word|icon)$", re.I
)
# The words for it in the languages Ultron speaks; OCR may drop the cedilla.
_SECRET = re.compile(
    r"\b(password|passcode|pass code|pin|cvv|cvc|parola\w*|[sş]ifre\w*|senha)\b|पासवर्ड",
    re.I,
)


def _mac_ocr(img: Any) -> list[list[list]] | None:
    """The same with macOS' Vision framework."""
    import io

    try:
        import objc
        import Vision
        from Foundation import NSData
    except ImportError:
        return None
    buf = io.BytesIO()
    img.save(buf, "png")
    lines = []
    with objc.autorelease_pool():
        data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setUsesLanguageCorrection_(False)  # button names aren't sentences
        request.setAutomaticallyDetectsLanguage_(True)
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
        ok, _error = handler.performRequests_error_([request], None)
        if not ok:
            return None
        for seen in request.results() or []:
            best = seen.topCandidates_(1)[0]
            text, words = str(best.string()), []
            for m in re.finditer(r"\S+", text):
                # Vision counts in UTF-16 units: an emoji before the word is two
                start = len(text[: m.start()].encode("utf-16-le")) // 2
                length = len(m[0].encode("utf-16-le")) // 2
                box, _error = best.boundingBoxForRange_error_((start, length), None)
                if box is None:
                    continue
                b = box.boundingBox()  # 0..1, from the bottom left
                width, height = b.size.width, b.size.height
                x, y = b.origin.x, 1 - b.origin.y - height
                words.append(
                    [m[0], x * img.width, y * img.height]
                    + [width * img.width, height * img.height]
                )
            if words:
                lines.append(words)
    return sorted(lines, key=lambda ws: (ws[0][2], ws[0][1]))  # top to bottom


def ocr(img: Any, scale: int = 2) -> list[list[list]] | None:
    """Lines of [word, x, y, width, height] in *img* pixels; None if OCR can't run."""
    if sys.platform == "darwin":
        return _mac_ocr(img)
    # small UI text reads better enlarged
    scale = max(1, min(scale, _MAX_SIDE // max(img.width, img.height)))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "screen.png")
        img.resize((img.width * scale, img.height * scale)).save(path)
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
                + [str(_SCRIPT), path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
    if r.returncode:
        return None
    lines = []
    for raw in (r.stdout or "").splitlines():
        if not raw.startswith("["):
            continue
        words = json.loads(raw)
        if words and isinstance(words[0], str):  # a one-word line isn't nested
            words = [words]
        lines.append(
            [
                [t, x / scale, y / scale, bw / scale, bh / scale]
                for t, x, y, bw, bh in words
            ]
        )
    return lines


def _plain(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text).strip().casefold()


def find(lines: list[list[list]], target: str) -> list[tuple[int, int, str]]:
    """Every place the target's words are written: (x, y of the middle, whole line)."""
    want = target.strip().strip("\"'“”")
    while (cut := _KIND.sub("", want)) != want:
        want = cut
    want = _plain(want)
    hits = []
    for words in lines if want else []:
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                if _plain(" ".join(w[0] for w in words[i:j])) != want:
                    continue
                left, right = words[i][1], words[j - 1][1] + words[j - 1][3]
                top = min(w[2] for w in words[i:j])
                bottom = max(w[2] + w[4] for w in words[i:j])
                line = " ".join(w[0] for w in words)
                hits.append(
                    (round((left + right) / 2), round((top + bottom) / 2), line)
                )
    return hits


def asks_for_secret(lines: list[list[list]]) -> bool:
    """A password, PIN or card-code label is written there."""
    return any(_SECRET.search(" ".join(w[0] for w in words)) for words in lines)
