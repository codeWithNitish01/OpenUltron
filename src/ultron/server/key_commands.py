"""Common shortcuts said in words, pressed without asking a model."""

from __future__ import annotations


def fold(text: str) -> set[str]:
    """Lowercase forms of a short command: the usual one and the Turkish one."""
    cleaned = text.strip()
    if cleaned.endswith((".", "!")):
        cleaned = cleaned[:-1]
    cleaned = " ".join(cleaned.split())
    lower_std = cleaned.lower()
    turkish = cleaned.replace("I", "ı").replace("İ", "i").lower()
    return {lower_std, turkish}


COMMANDS = {
    "new tab": "ctrl+t",
    "yeni sekme": "ctrl+t",
    "next tab": "ctrl+tab",
    "sonraki sekme": "ctrl+tab",
    "previous tab": "ctrl+shift+tab",
    "önceki sekme": "ctrl+shift+tab",
    "reopen closed tab": "ctrl+shift+t",
    "kapatılan sekmeyi aç": "ctrl+shift+t",
    "page down": "pagedown",
    "sayfa aşağı": "pagedown",
    "page up": "pageup",
    "sayfa yukarı": "pageup",
    "go back": "alt+left",
    "geri git": "alt+left",
    "go forward": "alt+right",
    "ileri git": "alt+right",
}


def parse(text: str) -> str | None:
    """The key combination for a whole spoken command, or None."""
    return next((COMMANDS[f] for f in fold(text) if f in COMMANDS), None)
