"""Cloud AI providers: which one answers first, its backups, and which read images.

Settings, in ~/.openjarvis/cloud-keys.env (read at each call, so an edit applies
without a restart; the file wins over the environment when it has the setting):

- DEFAULT_TEXT_PROVIDER: the provider tried first for answers. Empty: the older
  ULTRON_PROVIDER; empty too: OmniRoute.
- TEXT_PROVIDERS: backups for answers, in order, before the local model.
- DEFAULT_IMAGE_PROVIDER, IMAGE_PROVIDERS: the same for images (screen, camera,
  Pilot); both empty: NVIDIA, then OpenRouter. See vision_mode.

A list item is a provider name, or name=model for another model of it:
``gemini,openrouter=google/gemma-4-31b-it:free``. An item without its key is
skipped; a failed one is skipped for DOWN_FOR seconds.
"""

from __future__ import annotations

import logging
import os
import time

logger = logging.getLogger(__name__)

PROVIDERS = {  # name: (OpenAI-compatible base URL, key name, default model)
    # Defaults checked 2026-12-16; models come and go, so ULTRON_BRAIN_MODEL overrides.
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-6-luna"),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GEMINI_API_KEY",
        "gemini-3.8-flash",
    ),
    "claude": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-haiku-5-5"),
    "glm": ("https://api.z.ai/api/paas/v4", "ZAI_API_KEY", "glm-5.3-flash"),
    "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-chat"),
    "openrouter": (
        "https://openrouter.ai/api/v1",
        "OPENROUTER_API_KEY",
        "nvidia/nemotron-3.5-lightning:free",
    ),
    "nvidia": (
        "https://integrate.api.nvidia.com/v1",
        "NVIDIA_API_KEY",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
    ),
    "custom": ("", "ULTRON_API_KEY", ""),  # any other: set ULTRON_API_BASE too
}
NAMES = {
    "openai": "OpenAI",
    "gemini": "Google Gemini",
    "claude": "Anthropic Claude",
    "glm": "Z.ai GLM",
    "deepseek": "DeepSeek",
    "openrouter": "OpenRouter",
    "nvidia": "NVIDIA",
    "custom": "a custom OpenAI-compatible service",
}

DEFAULT_TEXT = "DEFAULT_TEXT_PROVIDER"
TEXT_LIST = "TEXT_PROVIDERS"
DEFAULT_IMAGE = "DEFAULT_IMAGE_PROVIDER"
IMAGE_LIST = "IMAGE_PROVIDERS"
OLD_DEFAULT = "ULTRON_PROVIDER"  # before DEFAULT_TEXT_PROVIDER; still read

DOWN_FOR = 120  # seconds a failed provider or model is skipped
_down: dict[str, float] = {}
_warned: set[str] = set()


def keys() -> dict[str, str]:
    """The settings in ~/.openjarvis/cloud-keys.env, read fresh at each call so
    an edit applies without a restart."""
    from ultron.server.cloud_router import _load_keys

    return _load_keys()


def setting(name: str, values: dict[str, str] | None = None) -> str:
    """A setting: the keys file decides when it has it (even empty), else the
    environment (loaded from the file when Ultron started)."""
    values = keys() if values is None else values
    if name in values:
        return (values[name] or "").strip()
    return os.environ.get(name, "").strip()


def key_for(name: str, values: dict[str, str] | None = None) -> str:
    """The API key of a provider ("" when not set). Never log it."""
    values = keys() if values is None else values
    key_name = PROVIDERS[name][1]
    return values.get(key_name) or os.environ.get(key_name, "")


def default_text_provider(values: dict[str, str] | None = None) -> str:
    """The provider tried first for answers, lower case: "" for OmniRoute. May be
    a name Ultron doesn't know; callers check it against PROVIDERS."""
    values = keys() if values is None else values
    return (setting(DEFAULT_TEXT, values) or setting(OLD_DEFAULT, values)).lower()


def parse(text: str) -> list[tuple[str, str]]:
    """'gemini, openrouter=model' -> [("gemini", ""), ("openrouter", "model")].
    Unknown providers are left out, with one warning each."""
    out = []
    for item in text.split(","):
        name, _, model = item.strip().partition("=")
        name = name.strip().lower()
        if not name:
            continue
        if name not in PROVIDERS:
            if name not in _warned:
                _warned.add(name)
                logger.warning(
                    "Unknown AI provider '%s' in the settings: skipped", name
                )
            continue
        out.append((name, model.strip()))
    return out


def base_url(name: str, values: dict[str, str] | None = None) -> str:
    """The provider's OpenAI-compatible base URL (custom: ULTRON_API_BASE)."""
    if name == "custom":
        return setting("ULTRON_API_BASE", values).rstrip("/")
    return PROVIDERS[name][0]


def text_backups(values: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """TEXT_PROVIDERS as (provider, model): model filled from the provider's default."""
    values = keys() if values is None else values
    out = []
    for name, model in parse(setting(TEXT_LIST, values)):
        model = model or PROVIDERS[name][2]
        if model and (name, model) not in out:
            out.append((name, model))
    return out


def label(name: str) -> str:
    """A provider's display name (``gemini`` -> ``Google Gemini``); others as-is."""
    return NAMES.get(name, name)


def is_down(tag: str) -> bool:
    """Did this ``url|model`` fail within the last DOWN_FOR seconds? Then it
    is skipped, unless nothing else is left."""
    return time.time() - _down.get(tag, 0) < DOWN_FOR


def mark_down(tag: str) -> None:
    """It failed: skip this ``url|model`` for DOWN_FOR seconds."""
    _down[tag] = time.time()


def mark_up(tag: str) -> None:
    """It answered again: stop skipping it."""
    _down.pop(tag, None)
