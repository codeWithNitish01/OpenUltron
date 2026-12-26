"""Runtime brain settings: provider, models and local/cloud mode, switched from the HUD.

The HUD's Settings drawer (and the tray's quick model switcher) read and change these
through ``ultron_brain``'s routes instead of hand-editing ``cloud-keys.env`` and
restarting Ultron.

Storage: one file, ``~/.openjarvis/cloud-keys.env`` — the same one
``Start Ultron.cmd --setup`` writes. Choices and keys both live there, so a change
made in either place is the change that is used: two stores meant the JSON always
won and a ``--setup`` edit was silently ignored. API keys are write-only; no
endpoint returns one, the status only says whether a key is set.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

MODES = ("cloud-first", "local-only")
LIMITS = ("local", "cloud")

# Keys in cloud-keys.env this module reads and writes.
MIRRORED = {
    "provider": "ULTRON_PROVIDER",
    "api_base": "ULTRON_API_BASE",
    "cloud_model": "ULTRON_BRAIN_MODEL",
    "local_model": "OMNIROUTE_LOCAL_FALLBACK",
    "vision_model": "ULTRON_VISION_MODEL",
    "ollama_host": "OLLAMA_HOST",
    "mode": "ULTRON_BRAIN_MODE",
    "allow_cloud_fallback": "ULTRON_ALLOW_CLOUD_FALLBACK",
}
DEFAULTS: dict[str, Any] = {
    "provider": "",
    "api_base": "",
    "cloud_model": "",
    "local_model": "",
    "vision_model": "",
    "ollama_host": "",
    "mode": "cloud-first",
    # Opt-in: when the cloud brain fails, try the local Ollama model too.
    # Off by default: a local-first app must never quietly send a prompt to the cloud.
    "allow_cloud_fallback": False,
}

_CACHE: dict[str, Any] | None = None
_CACHE_STAMP: tuple[float, tuple[str, ...]] | None = None


def _stamp() -> tuple[float, tuple[str, ...]]:
    """What a cached read is valid for: the file's mtime AND the environment.

    The environment is a source as well (a shell export, or apply_env after a
    save), so it belongs in the key. Without it, a machine with no
    cloud-keys.env stamps -1.0 forever and the first read is served for the life
    of the process: the doctor switching the local model, or a settings save,
    would change nothing the running server could see.
    """
    try:
        mtime = keys_file().stat().st_mtime
    except OSError:
        mtime = -1.0
    return mtime, tuple(os.environ.get(key, "") for key in MIRRORED.values())


def keys_file() -> Path:
    return get_config_dir() / "cloud-keys.env"


def read_env_file(path: Path | None = None) -> dict[str, str]:
    """KEY=value lines of cloud-keys.env ({} when missing)."""
    path = path or keys_file()
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return values
    for raw in text.splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            values[k.strip()] = v
    return values


class UnsafeValue(ValueError):
    """A setting would break cloud-keys.env (a line break, a quote, an escape)."""


def check_value(field: str, value: str) -> str:
    """Refuse anything that cannot sit on one ``KEY=value`` line.

    ``_write_env_key`` writes ``key=value`` raw, so a newline in a value would
    append a second setting (``cloud_model="x\\nOLLAMA_HOST=..."`` wrote an
    OLLAMA_HOST line), and the reader strips quotes so a leading quote would
    change the value it reads back. Keys are not exempt: the same file holds them.
    """
    text = str(value)
    for ch in ("\r", "\n", "\0"):
        if ch in text:
            raise UnsafeValue(f"{field} must be a single line (no line breaks)")
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise UnsafeValue(f"{field} must not contain control characters")
    if text != text.strip():
        raise UnsafeValue(f"{field} must not start or end with a space")
    if text[:1] in ("'", '"') or text[-1:] in ("'", '"'):
        raise UnsafeValue(f"{field} must not start or end with a quote")
    return text


def _write_env_key(key: str, value: str, path: Path | None = None) -> None:
    """Set KEY=value in cloud-keys.env, keeping every other line, atomically."""
    path = path or keys_file()
    check_value(key, value)
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        lines = []
    value_line = f"{key}={value}"
    out: list[str] = []
    replaced = False
    for line in lines:
        stripped = line.strip()
        if (
            not stripped.startswith("#")
            and "=" in stripped
            and stripped.split("=", 1)[0].strip() == key
        ):
            if not replaced:
                out.append(value_line)
                replaced = True
            continue
        out.append(line)
    if not replaced:
        out.append(value_line)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(out) + "\n")
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def read() -> dict[str, Any]:
    """Effective settings: defaults, then cloud-keys.env, then the environment.

    The file wins over the environment on purpose. The environment only holds a
    value the file has none for (a provider exported by a shell), so a setting
    saved here is the one in use and a key replaced here is not shadowed by the
    copy the process started with.
    """
    global _CACHE, _CACHE_STAMP
    stamp = _stamp()
    if _CACHE is not None and _CACHE_STAMP == stamp:
        return dict(_CACHE)
    env = read_env_file()
    out = dict(DEFAULTS)
    for field, env_key in MIRRORED.items():
        if env_key in env:
            # Present, even when empty: an empty line is a value the user cleared,
            # and falling through to the environment would resurrect the old one.
            out[field] = env[env_key]
        elif os.environ.get(env_key, "").strip():
            out[field] = os.environ[env_key]
    # Boolean: file value may be a str "true"/"false".
    out["allow_cloud_fallback"] = _as_bool(out.get("allow_cloud_fallback", False))
    if out.get("mode") not in MODES:
        out["mode"] = "cloud-first"
    _CACHE, _CACHE_STAMP = dict(out), stamp
    return out


def get(field: str, default: Any = None) -> Any:
    return read().get(field, default)


def update(changes: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    """Persist changed settings to cloud-keys.env and return the new state.

    Only the keys named in ``changes`` are written, so every other line — another
    setting, a comment, a key — is left exactly as it was.
    """
    path = path or keys_file()
    allowed = set(MIRRORED)
    cleaned: dict[str, Any] = {}
    for field, value in changes.items():
        if field not in allowed:
            continue
        if field == "allow_cloud_fallback":
            cleaned[field] = _as_bool(value)
        elif field == "mode":
            if value not in MODES:
                raise ValueError(f"mode must be one of: {', '.join(MODES)}")
            cleaned[field] = value
        else:
            text = "" if value is None else str(value).strip()
            cleaned[field] = "" if value is None else check_value(field, text)
    # A provider's base URL belongs to that provider: keeping the old one after a
    # switch sent the new provider's key to the old provider's address.
    if "provider" in cleaned and "api_base" not in cleaned:
        cleaned["api_base"] = ""
    for field, value in cleaned.items():
        env_value = ("true" if value else "false") if isinstance(value, bool) else value
        _write_env_key(MIRRORED[field], env_value, path)
    current = read()
    current.update(cleaned)
    return current


def set_api_key(provider: str, key: str) -> None:
    """Write a provider's API key into cloud-keys.env (write-only; never read back)."""
    from ultron.server.ultron_brain import PROVIDERS

    key = (key or "").strip()
    if not key:
        return
    name = (provider or "").strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"unknown provider: {provider!r}")
    key_name = PROVIDERS[name][1]
    _write_env_key(key_name, key)
    # The process reads the key from the environment first, so a new one would be
    # shadowed by the old until a restart: adopt it now.
    os.environ[key_name] = key


def key_is_set(provider: str) -> bool:
    """Whether a configured key exists for *provider* (the value is never returned)."""
    from ultron.server.ultron_brain import PROVIDERS

    name = (provider or "").strip().lower()
    if name not in PROVIDERS:
        return False
    key_name = PROVIDERS[name][1]
    if os.environ.get(key_name, "").strip():
        return True
    return bool(read_env_file().get(key_name, "").strip())


def apply_env() -> dict[str, Any]:
    """Push the saved settings into os.environ so the running server uses them."""
    s = read()
    mapping = {
        "provider": "ULTRON_PROVIDER",
        "api_base": "ULTRON_API_BASE",
        "cloud_model": "ULTRON_BRAIN_MODEL",
        "local_model": "OMNIROUTE_LOCAL_FALLBACK",
        "vision_model": "ULTRON_VISION_MODEL",
        "ollama_host": "OLLAMA_HOST",
        "mode": "ULTRON_BRAIN_MODE",
    }
    for field, env_key in mapping.items():
        value = s.get(field, "")
        if value:
            os.environ[env_key] = str(value)
        else:
            os.environ.pop(env_key, None)
    os.environ["ULTRON_ALLOW_CLOUD_FALLBACK"] = (
        "true" if s.get("allow_cloud_fallback") else "false"
    )
    return s


def provider_label(provider: str | None = None) -> str:
    name = (
        (provider if provider is not None else read().get("provider", ""))
        .strip()
        .lower()
    )
    if not name:
        return "OmniRoute"
    if name == "custom":
        base = read().get("api_base", "").strip().rstrip("/")
        return f"custom provider ({base})" if base else "custom provider"
    return name
