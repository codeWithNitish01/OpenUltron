"""The settings behind the graphical setup, as data in and data out.

The PowerShell installer draws a window; this module does everything that
window needs to know, so the answers are validated and written by the same code
the console setup uses instead of by a second implementation in PowerShell:

    python -m ultron.setup_ui describe     what the window shows, and the values
    python -m ultron.setup_ui models ...   which models a provider accepts with a key
    python -m ultron.setup_ui ollama ...   which models an Ollama has
    python -m ultron.setup_ui apply        write the answers to cloud-keys.env

Every command prints one JSON object and exits 0, or prints ``{"error": "..."}``
and exits 1: a window with no console needs a readable reason, not a traceback.

Nothing here ever prints a stored secret. ``describe`` reports whether a key is
set and how it may be shown masked, which is what the window puts in its field;
the window posts a key back only when the user types a new one.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from ultron import first_run

# The free-text settings the window offers, in the order it shows them.
TEXT_SETTINGS = ("ULTRON_CREATOR", "ULTRON_HOME_CITY")

# What the window may set through this module. Everything else in the keys file
# is left exactly as it was.
EDITABLE = (
    "ULTRON_PROVIDER",
    "ULTRON_API_BASE",
    "ULTRON_BRAIN_MODEL",
    "OLLAMA_HOST",
    "OMNIROUTE_LOCAL_FALLBACK",
    *TEXT_SETTINGS,
)

# Providers whose /models wants a different header than the Bearer the brain
# sends, so check_key() cannot tell a good key from a bad one.
UNCHECKABLE = tuple(c.provider for c in first_run.CHOICES if c.provider and not c.check)


# The console's two "no provider" answers - OmniRoute and local only - are one
# answer here. Nothing in the keys file tells them apart (both are
# ULTRON_PROVIDER=""), so two entries that save identically would be a choice
# the window cannot restore: reopening it would guess, and guess wrong for half
# the users. The console keeps both because it goes on to ask different
# questions; the window has no such follow-up.
_PC_ONLY_LABEL = "This PC only: Ollama (and OmniRoute when it is running)"


def providers() -> list[dict[str, Any]]:
    """The AI choices the window offers: the console setup's list, with the two
    provider-less answers merged, plus each choice's default model."""
    table = first_run.providers()
    out: list[dict[str, Any]] = []
    merged = False
    for c in first_run.CHOICES:
        if not c.provider:
            if merged:
                continue
            merged = True
        base, key_name, default_model = table.get(c.provider, ("", "", ""))
        out.append(
            {
                "label": _PC_ONLY_LABEL if not c.provider else c.label,
                "provider": c.provider,
                "url": c.url,
                "base_url": base,
                "key_name": key_name,
                "default_model": default_model,
                "check": c.check,
            }
        )
    return out


def describe() -> dict[str, Any]:
    """Everything the window shows on open. Stored values come back masked."""
    v = first_run.read_keys()
    keys = {name: first_run.mask(v.get(name, "")) for name in first_run.key_names()}
    set_ = {name: bool(v.get(name)) for name in first_run.key_names()}
    # The address Ollama will be called at, from the stored setting: empty
    # means the default, and "localhost" or "0.0.0.0" mean this PC.
    ollama = first_run.ollama_url(v.get("OLLAMA_HOST", "").strip() or None)
    return {
        "keys_file": str(first_run.keys_file()),
        "providers": providers(),
        "current": {
            "ULTRON_PROVIDER": v.get("ULTRON_PROVIDER", ""),
            "ULTRON_API_BASE": v.get("ULTRON_API_BASE", ""),
            "ULTRON_BRAIN_MODEL": v.get("ULTRON_BRAIN_MODEL", ""),
            "OLLAMA_HOST": v.get("OLLAMA_HOST", ""),
            "OMNIROUTE_LOCAL_FALLBACK": v.get("OMNIROUTE_LOCAL_FALLBACK", ""),
            **{name: v.get(name, "") for name in TEXT_SETTINGS},
        },
        "keys": keys,
        "key_set": set_,
        "ollama_effective_host": ollama,
        "defaults": {
            "local_model": first_run.DEFAULT_LOCAL_MODEL,
            "ollama": first_run.DEFAULT_OLLAMA,
        },
        "uncheckable": list(UNCHECKABLE),
    }


def cloud_models(base: str, key: str) -> list[str]:
    """Model ids a provider lists for this key, or [] when it lists nothing or
    cannot be reached. Never raises: an offline PC still gets the window."""
    if not base or not key:
        return []
    try:
        import httpx

        r = httpx.get(
            f"{base.rstrip('/')}/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=8,
        )
        if not r.is_success:
            return []
        data: Any = r.json()
    except Exception:  # offline, a proxy, a provider that answers HTML
        return []
    if not isinstance(data, dict):
        return []
    items = data.get("data")
    if not isinstance(items, list):
        return []
    ids = [m.get("id") for m in items if isinstance(m, dict)]
    return [i for i in ids if isinstance(i, str) and i]


def models(provider: str, api_base: str, api_key: str) -> dict[str, Any]:
    """What to put in the model dropdown for a provider: what it lists, or the
    default when it lists nothing (no key yet, offline, or a provider that
    keeps its list to itself)."""
    table = first_run.providers()
    base = api_base.strip() or table.get(provider, ("", "", ""))[0]
    default = table.get(provider, ("", "", ""))[2]
    found = cloud_models(base, api_key.strip())
    return {
        "models": found or ([default] if default else []),
        "listed": bool(found),
        "default": default,
        "uncheckable": provider in UNCHECKABLE,
    }


def check(provider: str, api_base: str, api_key: str) -> dict[str, Any]:
    """Does the provider accept this key? None means "could not tell"."""
    table = first_run.providers()
    base = api_base.strip() or table.get(provider, ("", "", ""))[0]
    if provider in UNCHECKABLE:
        return {"ok": None, "reason": "this provider does not answer with a key check"}
    ok = first_run.check_key(base, api_key.strip())
    reason = {True: "the key works", False: "the provider refused this key"}.get(
        ok, "could not reach the provider"
    )
    return {"ok": ok, "reason": reason}


def ollama_models(host: str) -> dict[str, Any]:
    """Model names in an Ollama, or reachable=False when nothing answers there."""
    url = first_run.ollama_url(host or None)
    found = first_run.ollama_models(url)
    return {
        "url": url,
        "models": found or [],
        "reachable": found is not None,
    }


def _known_providers() -> set[str]:
    return {c.provider for c in first_run.CHOICES if c.provider}


def apply(values: dict[str, Any], *, check_model: bool = False) -> dict[str, Any]:
    """Merge the window's answers into the keys file and write it.

    Only the keys in EDITABLE are taken; everything else already in the file is
    kept as it was. An empty or absent api_key keeps the stored one, so saving
    the window a second time does not need the secret typed again.
    """
    doc = dict(values)
    provider = str(doc.get("provider", "")).strip()
    if provider and provider not in _known_providers():
        raise ValueError(f"Unknown ULTRON_PROVIDER '{provider}'")

    current = first_run.read_keys()
    out = dict(current)
    warnings: list[str] = []

    if provider:
        out["ULTRON_PROVIDER"] = provider
    elif "provider" in doc and not provider:
        out["ULTRON_PROVIDER"] = ""  # OmniRoute or local only

    for name, field in (
        ("ULTRON_BRAIN_MODEL", "model"),
        ("OLLAMA_HOST", "ollama_host"),
        ("OMNIROUTE_LOCAL_FALLBACK", "local_model"),
        ("ULTRON_CREATOR", "creator"),
        ("ULTRON_HOME_CITY", "city"),
    ):
        if field in doc:
            out[name] = str(doc[field]).strip()

    # The address a provider already knows is not written back: pinning it
    # would keep an old URL after the brain's table moves on. An address that
    # differs from the default (the "custom" choice always does) is kept.
    if "api_base" in doc:
        typed_base = str(doc["api_base"]).strip()
        default_base = first_run.providers().get(provider, ("", "", ""))[0]
        out["ULTRON_API_BASE"] = "" if typed_base == default_base else typed_base

    key_name = first_run.providers().get(provider, ("", "", ""))[1] if provider else ""
    typed = str(doc.get("api_key", "")).strip()
    if typed:
        if not key_name:
            warnings.append("This choice has no key to store; nothing was saved.")
        else:
            out[key_name] = typed

    if not out.get("OLLAMA_HOST"):
        out["OLLAMA_HOST"] = ""  # the default address; written empty on purpose

    # A model the provider does not list is still written: the list may be
    # stale, or the provider may keep it to itself. Say so instead of refusing.
    model = out.get("ULTRON_BRAIN_MODEL", "")
    if check_model and model and provider and key_name:
        listed = cloud_models(
            out.get("ULTRON_API_BASE", "")
            or first_run.providers().get(provider, ("", "", ""))[0],
            out.get(key_name, ""),
        )
        if listed and model not in listed:
            warnings.append(f"{provider} does not list '{model}'; check the name.")

    if provider == "custom" and not out.get("ULTRON_API_BASE"):
        warnings.append(
            "The custom choice needs an API address (ULTRON_API_BASE) as well as a key."
        )

    path = first_run.write_keys(out)
    return {"saved": str(path), "warnings": warnings}


def install_skill(name: str) -> dict[str, Any]:
    """Install a skill bundled with Ultron into the user's skills directory.

    Goes through SkillImporter, so the installed copy is the same thing
    `ultron skill install` writes: parsed, tool names translated, no scripts.
    """
    from ultron.skills.importer import SkillImporter
    from ultron.skills.parser import SkillParser
    from ultron.skills.sources.base import ResolvedSkill
    from ultron.skills.tool_translator import ToolTranslator

    bundled = _bundled_skill_dir(name)
    if bundled is None:
        raise ValueError(f"No bundled skill called '{name}'")
    resolved = ResolvedSkill(
        name=name,
        source="bundled",
        path=bundled,
        category="bundled",
        description="",
        commit="",
    )
    importer = SkillImporter(SkillParser(), ToolTranslator())
    result = importer.import_skill(resolved)
    return {
        "installed": bool(result.success and not result.skipped),
        "skipped": bool(result.skipped),
        "path": str(result.target_path),
        "warnings": list(result.warnings),
    }


def _bundled_skill_dir(name: str):
    from pathlib import Path

    root = Path(__file__).resolve().parent / "skills" / "bundled"
    if not root.is_dir():
        return None
    for child in sorted(root.iterdir()):
        if child.is_dir() and child.name == name:
            return child
    return None


def bundled_skills() -> list[dict[str, str]]:
    """Skills shipped with Ultron that the window may offer to install."""
    from pathlib import Path

    root = Path(__file__).resolve().parent / "skills" / "bundled"
    if not root.is_dir():
        return []
    out = []
    for child in sorted(root.iterdir()):
        if (child / "SKILL.md").exists():
            out.append({"name": child.name, "path": str(child)})
    return out


# -- command line -------------------------------------------------------------------


def _load(arg: str) -> dict[str, Any]:
    """A JSON object from an inline string or from a file (``@path``)."""
    if arg.startswith("@"):
        from pathlib import Path

        arg = Path(arg[1:]).read_text(encoding="utf-8-sig")
    doc = json.loads(arg) if arg else {}
    if not isinstance(doc, dict):
        raise ValueError("Expected a JSON object")
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ultron.setup_ui")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("describe")
    sub.add_parser("bundled-skills")

    # The key travels in a file, never on the command line: an argument is
    # visible to every process on the machine, a file only to its owner.
    for name in ("models", "check", "apply"):
        p = sub.add_parser(name)
        p.add_argument("values", help="JSON object, or @file holding one")
    sub.choices["apply"].add_argument("--check-model", action="store_true")

    p = sub.add_parser("ollama")
    p.add_argument("--host", default="")

    p = sub.add_parser("install-skill")
    p.add_argument("name")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "describe":
            out: Any = describe()
        elif args.cmd == "bundled-skills":
            out = {"skills": bundled_skills()}
        elif args.cmd == "models":
            doc = _load(args.values)
            out = models(
                str(doc.get("provider", "")),
                str(doc.get("api_base", "")),
                str(doc.get("api_key", "")),
            )
        elif args.cmd == "check":
            doc = _load(args.values)
            out = check(
                str(doc.get("provider", "")),
                str(doc.get("api_base", "")),
                str(doc.get("api_key", "")),
            )
        elif args.cmd == "ollama":
            out = ollama_models(args.host)
        elif args.cmd == "apply":
            out = apply(_load(args.values), check_model=args.check_model)
        else:
            out = install_skill(args.name)
    except Exception as exc:  # reported to the window, never raised into it
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
