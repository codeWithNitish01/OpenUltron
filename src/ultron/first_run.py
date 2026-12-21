"""First-time setup for the Ultron desktop app, asked in the console.

Asks which AI Ultron should think with, its key, which Ollama and local models to
use (an Ollama already running here or on another PC works), and the optional
extras, then writes ~/.openjarvis/cloud-keys.env. Every question can be left
empty, and the whole setup can be skipped: the file is then written with empty
values, ready to fill in by hand. `Start Ultron.cmd --setup` asks again, keeping
what is already there as the defaults.

Keys are typed hidden, only ever shown masked, and never logged.
"""

from __future__ import annotations

import getpass
import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ultron.core.paths import get_config_dir

Ask = Callable[[str], str]
Say = Callable[[str], None]

DEFAULT_LOCAL_MODEL = "qwen3.5:2b"  # small, runs on CPU, and can read images
DEFAULT_OLLAMA = "http://localhost:11434"
# Ollama's address, the model that answers locally, the model that reads the screen.
LOCAL_KEYS = ("OLLAMA_HOST", "OMNIROUTE_LOCAL_FALLBACK", "ULTRON_VISION_MODEL")
# The user's answer on screenshots going to a cloud vision model when no local
# model can read the screen: "1" yes, "0" no, empty = not asked yet (treated as no).
SCREEN_CLOUD = "ULTRON_SCREEN_CLOUD"
# Which cloud AIs answer (the default first, then backups) and which read images.
DEFAULT_TEXT = "DEFAULT_TEXT_PROVIDER"
TEXT_LIST = "TEXT_PROVIDERS"
DEFAULT_IMAGE = "DEFAULT_IMAGE_PROVIDER"
IMAGE_LIST = "IMAGE_PROVIDERS"
OLD_DEFAULT = "ULTRON_PROVIDER"  # the older name of DEFAULT_TEXT_PROVIDER
IMAGE_KEYS = (DEFAULT_IMAGE, IMAGE_LIST)
SETUP_HINT = "Start Ultron.cmd --setup"


def keys_file() -> Path:
    return get_config_dir() / "cloud-keys.env"


def config_file() -> Path:
    return get_config_dir() / "config.toml"


@dataclass(frozen=True)
class Choice:
    label: str
    provider: str = ""  # DEFAULT_TEXT_PROVIDER; "" = OmniRoute or local only
    url: str = ""  # where to get a key
    check: bool = True  # GET <base>/models with the key tells a bad key from a good one
    omniroute: bool = False


# Base URLs, key names and default models come from the brain (one source of truth).
CHOICES: tuple[Choice, ...] = (
    Choice("NVIDIA Nemotron (free, recommended)", "nvidia", "https://build.nvidia.com"),
    Choice("OpenRouter free models", "openrouter", "https://openrouter.ai/keys"),
    Choice("Google Gemini (free tier)", "gemini", "https://aistudio.google.com/apikey"),
    Choice("Z.ai GLM", "glm", "https://z.ai"),
    Choice("OpenAI (paid)", "openai", "https://platform.openai.com/api-keys"),
    Choice(
        "Anthropic Claude (paid)",
        "claude",
        "https://console.anthropic.com",
        check=False,  # its /models wants x-api-key, not the Bearer the brain sends
    ),
    Choice("DeepSeek (paid)", "deepseek", "https://platform.deepseek.com"),
    Choice("Another OpenAI-compatible service (Groq, Mistral, LM Studio...)", "custom"),
    Choice("OmniRoute: a local router across free models", omniroute=True),
    Choice("Local only: Ollama on this PC, no cloud"),
)

# What the file holds, in order: (key, question, secret). The provider block is
# filled from the AI choice; the rest are the optional extras.
PROVIDER_KEYS = (DEFAULT_TEXT, TEXT_LIST, "ULTRON_API_BASE", "ULTRON_BRAIN_MODEL")
EXTRAS: tuple[tuple[str, str, bool], ...] = (
    ("ULTRON_CREATOR", "Your name (swapped in on this PC only, never sent out)", False),
    ("ULTRON_HOME_CITY", "Your city, for weather and the morning brief", False),
    ("TELEGRAM_BOT_TOKEN", "Telegram bot token, from @BotFather", True),
    ("GMAIL_ADDRESS", "Gmail address, to read mail and draft replies", False),
    ("GMAIL_APP_PASSWORD", "Gmail App password (not your real password)", True),
    ("GOOGLE_CALENDAR_ICS", 'Google Calendar "secret address in iCal format"', True),
)


def providers() -> dict[str, tuple[str, str, str]]:
    """The brain's table: name -> (base URL, key name, default model)."""
    from ultron.server.providers import PROVIDERS

    return PROVIDERS


def image_models() -> dict[str, list[str]]:
    """The providers that can read images, and their default image models."""
    from ultron.server.vision_mode import IMAGE_MODELS

    return IMAGE_MODELS


def default_provider(v: dict[str, str]) -> str:
    """The provider answers come from first ("" = OmniRoute or local only)."""
    return (v.get(DEFAULT_TEXT) or v.get(OLD_DEFAULT) or "").strip().lower()


def image_order(v: dict[str, str]) -> list[str]:
    """The image providers in order, as the settings say (names only)."""
    from ultron.server.providers import parse
    from ultron.server.vision_mode import DEFAULT_ORDER

    first, rest = v.get(DEFAULT_IMAGE, ""), v.get(IMAGE_LIST, "")
    items = parse(first)[:1] + parse(rest) if first or rest else parse(DEFAULT_ORDER)
    return list(dict.fromkeys(name for name, _ in items))


def cloud_images_possible(v: dict[str, str]) -> bool:
    """Is a key set for any provider that can read images?"""
    return any(v.get(providers()[name][1]) for name in image_models())


def key_names() -> list[str]:
    return list(dict.fromkeys(k for _, k, _ in providers().values()))


# -- the keys file ------------------------------------------------------------------


def read_keys(path: Path | None = None) -> dict[str, str]:
    """KEY=value lines of the keys file ({} when it doesn't exist)."""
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


def render(values: dict[str, str]) -> str:
    """The keys file: every known setting, empty ones included, so it can be edited
    by hand later. Settings this setup doesn't know about are kept at the end."""
    v = dict(values)
    lines = [
        "# Ultron's keys and settings. Read when Ultron starts: after editing, quit",
        "# Ultron (right-click the orb or tray icon > Quit) and start it again.",
        f"# Empty lines are ignored. To be asked again: {SETUP_HINT}",
        "",
        "# Which AI Ultron thinks with: nvidia, openrouter, gemini, glm, openai,",
        "# claude, deepseek or custom. Empty = OmniRoute if installed, else local.",
        "# TEXT_PROVIDERS: backups when it fails, in order (gemini,openrouter). An",
        "# item can name another model: openrouter=google/gemma-4-31b-it:free",
    ]
    if not v.get(OLD_DEFAULT):  # replaced by DEFAULT_TEXT_PROVIDER: drop it empty
        v.pop(OLD_DEFAULT, None)
    lines += [f"{k}={v.pop(k, '')}" for k in PROVIDER_KEYS]
    lines += ["", "# Provider keys (only the one for your provider is needed)"]
    lines += [f"{k}={v.pop(k, '')}" for k in key_names()]
    lines += ["", "# Optional extras"]
    lines += [f"{k}={v.pop(k, '')}" for k, _, _ in EXTRAS]
    lines += [
        "",
        "# Local AI (Ollama): its address, the model that answers when the cloud",
        "# can't be reached (or always, with no provider), and the model that reads",
        "# your screen. Empty = http://localhost:11434 and qwen3.5:2b.",
    ]
    lines += [f"{k}={v.pop(k, '')}" for k in LOCAL_KEYS]
    lines += [
        "",
        "# 'What's on my screen' when no local model can read it: 1 = you allowed the",
        "# screenshot to go to a cloud image model (never while a password field",
        "# shows). 0 = you said no. Empty = not asked yet (no).",
        "# Without a 1, screenshots never leave this PC.",
        f"{SCREEN_CLOUD}={v.pop(SCREEN_CLOUD, '')}",
        "",
        "# The cloud models that read images (screen, camera, Pilot): the default",
        "# first, then the list in order: nvidia, openrouter, gemini, openai, claude,",
        "# or name=model. Both empty = nvidia, then openrouter.",
    ]
    lines += [f"{k}={v.pop(k, '')}" for k in IMAGE_KEYS]
    if v:
        lines += ["", "# Other settings"] + [f"{k}={val}" for k, val in v.items()]
    return "\n".join(lines) + "\n"


def write_keys(values: dict[str, str], path: Path | None = None) -> Path:
    path = path or keys_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(render(values), encoding="utf-8")
    os.replace(tmp, path)  # never a half-written keys file
    return path


def mask(value: str) -> str:
    if not value:
        return "(not set)"
    return f"{value[:6]}...{value[-4:]}" if len(value) > 14 else "*" * 8


# -- checks -------------------------------------------------------------------------


def check_key(base: str, key: str) -> bool | None:
    """True: the provider accepts the key. False: it refuses it. None: can't tell
    (offline, or the provider has no models list)."""
    try:
        r = httpx.get(
            f"{base.rstrip('/')}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=8,
        )
    except httpx.HTTPError:
        return None
    if r.status_code in (401, 403):
        return False
    return True if r.is_success else None


@dataclass(frozen=True)
class LocalModel:
    name: str
    size_gb: float
    vision: bool | None  # can it read images? None: this Ollama doesn't say


def ollama_url(text: str | None = None) -> str:
    """A full Ollama address from what people type, or from OLLAMA_HOST when text is
    None: 'localhost', '192.168.1.20', ':11435' and '0.0.0.0:11434' (a server bind
    address, reached as localhost) all become http://host:port."""
    if text is None:
        text = os.environ.get("OLLAMA_HOST", "")
    raw = text.strip() or DEFAULT_OLLAMA
    if raw.startswith(":"):
        raw = "localhost" + raw
    if "://" not in raw:
        raw = f"http://{raw}"
    u = urlparse(raw)
    host = u.hostname or "localhost"
    if host in ("0.0.0.0", "::"):
        host = "localhost"
    if ":" in host:  # IPv6
        host = f"[{host}]"
    try:
        port = u.port or 11434
    except ValueError:
        port = 11434
    return f"{u.scheme}://{host}:{port}"


def ollama_list(url: str | None = None) -> list[LocalModel] | None:
    """The models in an Ollama, or None when nothing answers there."""
    try:
        r = httpx.get(f"{ollama_url(url)}/api/tags", timeout=3)
        r.raise_for_status()
        found = []
        for m in r.json().get("models", []):
            caps = m.get("capabilities")
            found.append(
                LocalModel(
                    m.get("name", ""),
                    round((m.get("size") or 0) / 1e9, 1),
                    None if caps is None else "vision" in caps,
                )
            )
        return found
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        return None


def ollama_models(url: str | None = None) -> list[str] | None:
    """Model names in an Ollama, or None when nothing answers there."""
    models = ollama_list(url)
    return None if models is None else [m.name for m in models]


def has_model(models: list[str], wanted: str) -> bool:
    wanted = wanted if ":" in wanted else f"{wanted}:latest"
    return wanted in models


def pull(url: str, model: str, say: Say) -> bool:
    """Download a model into the Ollama at url, showing progress. True when done.
    Through Ollama's API, so it works for an Ollama on another PC too."""
    shown = None
    try:
        with httpx.stream(
            "POST",
            f"{url}/api/pull",
            json={"model": model},
            timeout=httpx.Timeout(30, read=None),
        ) as r:
            r.raise_for_status()
            for raw in r.iter_lines():
                if not raw.strip():
                    continue
                d = json.loads(raw)
                if d.get("error"):
                    say(f"  [X] {d['error']}")
                    return False
                status = d.get("status", "")
                pct = (
                    (100 * d.get("completed", 0) // d["total"])
                    if d.get("total")
                    else -1
                )
                if (status, pct // 10) != shown:  # a line per status and each 10%
                    shown = (status, pct // 10)
                    say(f"  {status}" + (f" {pct}%" if pct >= 0 else ""))
                if status == "success":
                    return True
    except (httpx.HTTPError, ValueError) as e:
        say(f"  [X] The download failed: {e}")
    return False


def omniroute_installed() -> bool:
    appdata = os.environ.get("APPDATA")
    if appdata and (Path(appdata) / "npm" / "omniroute.cmd").exists():
        return True
    return shutil.which("omniroute") is not None


# -- the questions ------------------------------------------------------------------


class Skip(Exception):
    """The user chose to skip the setup."""


def _yes(ask: Ask, question: str, default: bool) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    while True:
        a = ask(f"{question} {hint}: ").strip().lower()
        if not a:
            return default
        if a in ("y", "yes"):
            return True
        if a in ("n", "no"):
            return False


def _value(ask: Ask, secret: Ask, question: str, current: str, hidden: bool) -> str:
    """One setting. Enter keeps the current value; '-' clears it."""
    if current:
        shown = mask(current) if hidden else current
        question += f" [Enter keeps {shown}, - clears]"
    else:
        question += " [Enter to skip]"
    a = (secret if hidden else ask)(f"{question}: ").strip()
    if a == "-":
        return ""
    return a or current


def _pick(ask: Ask, say: Say, current: str) -> Choice:
    say("")
    say("Which AI should Ultron think with?")
    for i, c in enumerate(CHOICES, 1):
        say(f"  {i:>2}) {c.label}")
    default = next(
        (i for i, c in enumerate(CHOICES, 1) if current and c.provider == current), 1
    )
    while True:
        a = ask(f"Choose 1-{len(CHOICES)} [{default}], or S to skip setup: ").strip()
        if a.lower() in ("s", "skip"):
            raise Skip
        n = int(a) if a.isdigit() else (default if not a else 0)
        if 1 <= n <= len(CHOICES):
            return CHOICES[n - 1]
        say(f"Please type a number from 1 to {len(CHOICES)}.")


def _ask_key(
    ask: Ask,
    secret: Ask,
    say: Say,
    choice: Choice,
    base: str,
    key_name: str,
    current: str,
) -> str:
    if choice.url:
        say(f"Get a key at {choice.url}")
    say("Typing is hidden. Paste with right-click or Ctrl+V, then press Enter.")
    while True:
        key = _value(ask, secret, f"{key_name}", current, hidden=True)
        if not key or key == current or not choice.check or not base:
            return key
        say("Checking the key...")
        ok = check_key(base, key)
        if ok:
            say("  [OK] The key works.")
            return key
        if ok is None:
            say("  [!] Couldn't check it (no internet, or the service didn't say).")
            say("      Saving it anyway.")
            return key
        say("  [X] The service refused this key.")
        if not _yes(ask, "Type it again?", True):
            return key


def _ai(ask: Ask, secret: Ask, say: Say, v: dict[str, str]) -> Choice:
    choice = _pick(ask, say, default_provider(v))
    v[OLD_DEFAULT] = ""  # its value moves to DEFAULT_TEXT_PROVIDER
    if not choice.provider:  # OmniRoute or local only: no provider settings
        for k in (DEFAULT_TEXT, "ULTRON_API_BASE", "ULTRON_BRAIN_MODEL"):
            v[k] = ""
        if choice.omniroute:
            _omniroute(say)
        else:
            say("Ultron will think with a model in Ollama only: chosen next.")
        return choice
    base, key_name, default_model = providers()[choice.provider]
    v[DEFAULT_TEXT] = choice.provider
    if choice.provider == "custom":
        while True:
            base = _value(
                ask,
                secret,
                "Service URL, ending in /v1 (e.g. https://api.groq.com/openai/v1)",
                v.get("ULTRON_API_BASE", ""),
                hidden=False,
            )
            if base.startswith(("http://", "https://")) or not base:
                break
            say("It must start with http:// or https://")
        v["ULTRON_API_BASE"] = base
    else:
        v["ULTRON_API_BASE"] = ""
    v[key_name] = _ask_key(
        ask, secret, say, choice, base, key_name, v.get(key_name, "")
    )
    model_q = "Model to use"
    if default_model:
        model_q += f" (empty = {default_model})"
    current = v.get("ULTRON_BRAIN_MODEL", "")
    if current == default_model:
        current = ""
    v["ULTRON_BRAIN_MODEL"] = _value(ask, secret, model_q, current, hidden=False)
    return choice


def _choice(name: str) -> Choice:
    return next(c for c in CHOICES if c.provider == name)


def _pick_list(
    ask: Ask, say: Say, names: list[str], current: list[str], question: str
) -> list[str]:
    """Several providers in order, by number ("2,3"). Enter keeps *current*;
    '-' picks none."""
    for i, name in enumerate(names, 1):
        say(f"  {i}) {_choice(name).label}")
    now = ",".join(str(names.index(n) + 1) for n in current if n in names)
    while True:
        a = ask(f"{question} [{now or 'none'}; - for none]: ").strip()
        if not a:
            return [n for n in current if n in names]
        if a == "-":
            return []
        parts = [x.strip() for x in a.split(",") if x.strip()]
        if all(x.isdigit() and 1 <= int(x) <= len(names) for x in parts):
            return list(dict.fromkeys(names[int(x) - 1] for x in parts))
        say(f"Type numbers from 1 to {len(names)}, separated by commas.")


def _keys_for(ask: Ask, secret: Ask, say: Say, v: dict[str, str], names) -> None:
    """Ask the key of each provider that hasn't one yet."""
    for name in names:
        base, key_name, _ = providers()[name]
        if not v.get(key_name):
            say("")
            say(f"{_choice(name).label} needs its key.")
            v[key_name] = _ask_key(ask, secret, say, _choice(name), base, key_name, "")


def _backups(ask: Ask, secret: Ask, say: Say, v: dict[str, str]) -> None:
    """Cloud AIs to try, in order, when the default one fails (before the local
    model). Saved as TEXT_PROVIDERS; an item's own model (name=model) is kept."""
    from ultron.server.providers import parse

    default = default_provider(v)
    names = [c.provider for c in CHOICES if c.provider not in ("", "custom", default)]
    current = parse(v.get(TEXT_LIST, ""))
    say("")
    say("-- Backup AIs --")
    say("When the main AI fails or hits its limit, Ultron can ask another one")
    say("before its local model. Pick any, in order (each needs its own key):")
    picked = _pick_list(
        ask, say, names, [n for n, _ in current], "Backups, in order (e.g. 2,3)"
    )
    models = dict(current)
    v[TEXT_LIST] = ",".join(f"{n}={models[n]}" if models.get(n) else n for n in picked)
    _keys_for(ask, secret, say, v, [n for n in picked if n not in models])


def _image_providers(ask: Ask, secret: Ask, say: Say, v: dict[str, str]) -> None:
    """Which cloud models read images, in order: the first is saved as
    DEFAULT_IMAGE_PROVIDER, the rest as IMAGE_PROVIDERS."""
    names = list(image_models())
    current = image_order(v)
    say("")
    say("Which cloud AIs may read images, in order? The first is tried first;")
    say("if it fails or is busy, the next one.")
    picked = _pick_list(ask, say, names, current, "Image AIs, in order (e.g. 1,2)")
    if not picked:
        v[SCREEN_CLOUD] = "0"
        say("No cloud AI picked: screenshots never leave this PC.")
        return
    if picked != current:  # unchanged: the settings stay as they are (with models)
        v[DEFAULT_IMAGE], v[IMAGE_LIST] = picked[0], ",".join(picked[1:])
    _keys_for(ask, secret, say, v, [n for n in picked if n not in current])


def _omniroute(say: Say) -> None:
    if omniroute_installed():
        say("OmniRoute is installed. Ultron starts it for you.")
    else:
        say("OmniRoute isn't installed yet. Until it is, Ultron answers locally.")
        say("  Install it:  npm install -g omniroute")
    say("  Then open http://127.0.0.1:20128, add your provider keys, and make a")
    say('  combo named exactly "ultron-free" (README, step 4).')
    cfg = config_file()
    if not cfg.exists():
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(
            '[intelligence]\ndefault_model = "ultron-free"\n', encoding="utf-8"
        )
        say(f"  Wrote {cfg}")


def _extras(ask: Ask, secret: Ask, say: Say, v: dict[str, str]) -> None:
    say("")
    if not _yes(
        ask, "Add optional extras now (name, city, Telegram, Gmail, Calendar)?", False
    ):
        return
    for key, question, hidden in EXTRAS:
        v[key] = _value(ask, secret, question, v.get(key, ""), hidden)


def _ollama_address(ask: Ask, say: Say, current: str) -> tuple[str, list | None]:
    """Ask where Ollama runs until one answers, or the user leaves it.
    ('', None) when skipped; (url, None) when kept although nothing answered."""
    say("Where does your Ollama run? E.g. localhost:11434, :11435 for another port,")
    say("or 192.168.1.20:11434 for another PC.")
    while True:
        a = ask("Ollama address [Enter to skip]: ").strip()
        if not a:
            return "", None
        url = ollama_url(a)
        models = ollama_list(url)
        if models is not None:
            say(f"  [OK] Found Ollama at {url} with {len(models)} model(s).")
            return url, models
        say(f"  [X] Nothing answered at {url}.")
        if not _yes(ask, "Try another address?", True):
            if _yes(ask, f"Save {url} anyway (for when it is running)?", False):
                return url, None
            return "", None


def _pick_model(
    ask: Ask,
    say: Say,
    url: str,
    models: list[LocalModel],
    current: str,
    vision: bool = False,
) -> str:
    """One model from this Ollama, by number; or a name to download. '' = none."""
    names = [m.name for m in models]
    shown = [m for m in models if m.vision is not False] if vision else list(models)
    for i, m in enumerate(shown, 1):
        tag = "  (can read images)" if m.vision else ""
        say(f"  {i:>2}) {m.name}  {m.size_gb} GB{tag}")
    if not has_model(names, DEFAULT_LOCAL_MODEL):
        say(
            f"   d) Download {DEFAULT_LOCAL_MODEL} (about 2 GB; small, can read images)"
        )
    say("   Or type another model's name to download it (see ollama.com/library).")
    default = next(
        (str(i) for i, m in enumerate(shown, 1) if current and m.name == current),
        "",
    ) or next(
        (
            str(i)
            for i, m in enumerate(shown, 1)
            if has_model([m.name], DEFAULT_LOCAL_MODEL)
        ),
        "",
    )
    if not default:
        default = "1" if shown else "d"
    while True:
        a = ask(f"Choose [{default}], or - for none: ").strip() or default
        if a == "-":
            return ""
        if a.isdigit() and 1 <= int(a) <= len(shown):
            return shown[int(a) - 1].name
        name = DEFAULT_LOCAL_MODEL if a.lower() == "d" else a
        if a.isdigit() or " " in name:
            say("Please type a number from the list, d, a model name, or -.")
            continue
        if has_model(names, name):
            return name
        if _yes(ask, f"Download {name} into the Ollama at {url} now?", True):
            say(f"Downloading {name}...")
            if pull(url, name, say):
                say(f"  [OK] {name} is ready.")
                return name
            say("  The download didn't finish. Pick again, or - for none.")
            continue
        return name  # saved by name; download it later with: ollama pull <name>


def _ollama(ask: Ask, say: Say, v: dict[str, str], local_only: bool) -> bool:
    """Which Ollama (one already running here, another port, another PC) and which of
    its models answer and read the screen. True when a local model can read it."""
    say("")
    say("-- Local AI (Ollama) --")
    if local_only:
        say("Ultron thinks with a model in Ollama, on your own hardware.")
    else:
        say("Used when the cloud can't be reached, and to read your screen privately.")
    url = ollama_url(v.get("OLLAMA_HOST") or None)
    models = ollama_list(url)
    if models is not None:
        say(f"Found Ollama at {url} with {len(models)} model(s).")
        if not _yes(ask, "Use this Ollama?", True):
            url, models = _ollama_address(ask, say, url)
    else:
        say(f"No Ollama answered at {url}.")
        say("(Not installed? Get it at https://ollama.com/download)")
        url, models = _ollama_address(ask, say, url)
    if not url:
        if local_only:
            say("[!] With no Ollama and no cloud AI, Ultron can only run instant")
            say("    commands (time, volume, apps). Run setup again to add one.")
        return False
    v["OLLAMA_HOST"] = url
    if models is None:  # saved for later: its models can't be listed now
        say("Its models can't be listed now; run setup again once it is running.")
        return False
    say("")
    say("Which model should answer" + (":" if local_only else " when offline:"))
    chat = _pick_model(
        ask, say, url, models, v.get("OMNIROUTE_LOCAL_FALLBACK") or DEFAULT_LOCAL_MODEL
    )
    v["OMNIROUTE_LOCAL_FALLBACK"] = chat
    models = ollama_list(url) or models  # a download added one
    picked = next((m for m in models if m.name == chat), None)
    if picked is not None and picked.vision:
        say(f"{chat} can read images, so it also reads your screen.")
        v["ULTRON_VISION_MODEL"] = chat
        return True
    say("")
    say('Which model should read your screen ("what\'s on my screen")?')
    if not any(m.vision for m in models):
        say("None of your models can read images yet.")
    reader = _pick_model(
        ask,
        say,
        url,
        models,
        v.get("ULTRON_VISION_MODEL") or DEFAULT_LOCAL_MODEL,
        vision=True,
    )
    v["ULTRON_VISION_MODEL"] = reader
    return bool(reader) and has_model(
        [m.name for m in ollama_list(url) or models], reader
    )


def screen_consent(v: dict[str, str]) -> bool | None:
    """The user's answer on cloud screen reading: True, False, or None (not asked)."""
    value = v.get(SCREEN_CLOUD, "").strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    return None


def _screen_cloud(ask: Ask, say: Say, v: dict[str, str], local_ready: bool) -> None:
    """Ask, and only on a yes allow, screenshots to go to a cloud vision model when
    no local model can read the screen. The default is no; the answer is kept, so a
    no isn't asked again at every start."""
    say("")
    say("-- Reading your screen in the cloud --")
    if local_ready:
        say("Your local model reads your screen, so screenshots stay on this PC.")
        say("If it ever isn't available, Ultron can use the cloud instead:")
    else:
        say("No local model can read your screen, so 'what's on my screen' is off.")
        say("Ultron can use the cloud instead:")
    say("  - Only when you ask about your screen, and no local model can read it.")
    order = ", then ".join(_choice(n).label.split(" (")[0] for n in image_order(v))
    say(f"  - The screenshot goes to a cloud AI that reads images (now: {order};")
    say("    you can change that next). It shows whatever is on screen: messages,")
    say("    documents, tabs.")
    say("  - Never while a password field is showing. Ultron doesn't save it;")
    say("    the provider's own privacy policy applies.")
    if not cloud_images_possible(v):
        say("This needs a key for an AI that reads images (NVIDIA, OpenRouter,")
        say("Gemini, OpenAI or Claude), and none is set: it stays off.")
        return
    allowed = _yes(
        ask,
        "Allow sending screenshots to the cloud when no local model can read them?",
        screen_consent(v) is True,
    )
    v[SCREEN_CLOUD] = "1" if allowed else "0"
    say(
        f"Allowed. Turn it off any time: run setup again, or set {SCREEN_CLOUD}=0 "
        "in cloud-keys.env."
        if allowed
        else f"Not allowed: screenshots never leave this PC. ({SETUP_HINT} changes it.)"
    )


def _suggest(models: list[LocalModel], vision: bool = False) -> str | None:
    """An installed model to use instead of a missing one: for the screen one that can
    read images, to answer any but an embedding model."""
    for m in models:
        if vision and m.vision:
            return m.name
        if not vision and "embed" not in m.name.lower():
            return m.name
    return None


def review(ask: Ask, say: Say, keys: dict[str, str]) -> dict[str, str] | None:
    """At each start, before Ultron runs: when the local models set up aren't in
    Ollama any more, offer installed ones; when no local model can read the screen
    and the user was never asked, ask about the cloud. Asks nothing when all is well
    or already answered, and saves only a yes or an answer. The new settings, or
    None when nothing changed."""
    v = dict(keys)
    changed = False
    url = ollama_url(v.get("OLLAMA_HOST") or None)
    models = ollama_list(url)
    local_ready = False
    if models:
        names = [m.name for m in models]
        chat = v.get("OMNIROUTE_LOCAL_FALLBACK") or DEFAULT_LOCAL_MODEL
        other = _suggest(models)
        if not has_model(names, chat) and other:
            say("")
            say(f"The local model {chat} isn't in Ollama; {other} is.")
            if _yes(ask, f"Use {other} to answer when offline?", True):
                v["OMNIROUTE_LOCAL_FALLBACK"] = chat = other
                changed = True
        vision = v.get("ULTRON_VISION_MODEL") or DEFAULT_LOCAL_MODEL
        picked = next((m for m in models if has_model([m.name], vision)), None)
        local_ready = picked is not None and picked.vision is not False
        reader = _suggest(models, vision=True)
        if not local_ready and reader:
            why = "isn't in Ollama" if picked is None else "can't read images"
            say("")
            say(f"The screen-reading model {vision} {why}; {reader} can read images.")
            if _yes(ask, f"Use {reader} to read your screen?", True):
                v["ULTRON_VISION_MODEL"] = reader
                local_ready = changed = True
    if not local_ready and screen_consent(v) is None and cloud_images_possible(v):
        _screen_cloud(ask, say, v, local_ready)
        changed = True
    if not changed:
        return None
    write_keys(v)
    say(f"[OK] Saved {keys_file()}")
    return v


def run(
    ask: Ask = input,
    secret: Ask = getpass.getpass,
    say: Say = print,
    first_time: bool = True,
) -> dict[str, str] | None:
    """Ask the setup questions. The settings to save, or None when skipped."""
    v = read_keys()
    say("")
    say("=" * 64)
    say("  Ultron setup" + ("" if not first_time else ": first start"))
    say("=" * 64)
    say("Ultron needs an AI to think with (most choices below are free), and can")
    say("use a few optional extras. Every question can be left empty.")
    say(f"You can come back to this any time with: {SETUP_HINT}")
    try:
        choice = _ai(ask, secret, say, v)
        local_only = not choice.provider and not choice.omniroute
        if local_only:
            v[TEXT_LIST] = ""
        else:
            _backups(ask, secret, say, v)
        reads_screen = _ollama(ask, say, v, local_only=local_only)
        _screen_cloud(ask, say, v, reads_screen)
        if screen_consent(v):
            _image_providers(ask, secret, say, v)
        _extras(ask, secret, say, v)
    except (Skip, KeyboardInterrupt, EOFError):
        say("")
        say("Setup skipped.")
        return None
    say("")
    say("Your settings:")
    shown = (*PROVIDER_KEYS, *key_names(), *LOCAL_KEYS, SCREEN_CLOUD, *IMAGE_KEYS)
    for k in (*shown, *(k for k, _, _ in EXTRAS)):
        if v.get(k):
            hidden = k.endswith(("_KEY", "_TOKEN", "_PASSWORD", "_ICS"))
            say(f"  {k} = {mask(v[k]) if hidden else v[k]}")
    try:
        if not _yes(ask, f"Save them to {keys_file()}?", True):
            say("Not saved.")
            return None
    except (KeyboardInterrupt, EOFError):
        return None
    return v


def ensure(force: bool = False, interactive: bool = True, say: Say = print) -> Path:
    """First start (no keys file), or force: ask the setup questions and save. Skipped
    on a first start, the file is still made, with empty values to fill in later."""
    path = keys_file()
    if path.exists() and not force:
        return path
    first = not path.exists()
    values = run(say=say, first_time=first) if interactive else None
    if values is not None:
        write_keys(values, path)
        say(f"[OK] Saved {path}")
    elif first:
        write_keys({}, path)
        say(f"Made {path} with empty values: fill it in, or run {SETUP_HINT}")
    return path
