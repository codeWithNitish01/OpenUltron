"""Check for newer Ultron releases on this repository's GitHub releases."""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from pathlib import Path

from ultron.core.paths import get_config_dir

logger = logging.getLogger(__name__)

_CACHE_PATH = get_config_dir() / "version-check.json"
_CACHE_TTL = 86400  # 24 hours
# Where this build actually comes from. It used to poll PyPI's "openjarvis", which
# is the upstream project: a fork user on 1.0.4 of *this* code was told to upgrade
# to a 1.0.4 wheel of *that* one, and `ultron self-update` then ran `git pull` on a
# checkout that was already current. One literal constant, query included, because
# urllib supports file:// and the security scanner requires a fixed URL.
_RELEASES_URL = (
    "https://api.github.com/repos/codeWithNitish01/OpenUltron/releases?per_page=50"
)

# `ultron-v1.2.0` is a desktop release; `android-v1.0.4-test` cannot be installed
# on a PC, and telling a desktop user about it is worse than saying nothing.
_RELEASE_TAG = re.compile(r"^(?:ultron-)?v(?P<version>\d+\.\d+\.\d+)$")


def _config_path() -> Path:
    """Resolve the config path, honoring ``OPENJARVIS_CONFIG`` like core.config."""
    override = os.environ.get("OPENJARVIS_CONFIG")
    if override:
        return Path(override).expanduser()
    return get_config_dir() / "config.toml"


# Commands that surface the "new version available" nudge. We deliberately
# cast a wide net for interactive commands (anything a human runs at a
# terminal and would benefit from knowing about an update), and skip
# automation-facing ones (``_bootstrap``, ``daemon``, ``host``) so we
# don't add noise to background processes or CI.
_CHECK_COMMANDS = {
    "ask",
    "chat",
    "serve",
    "doctor",
    "init",
    "quickstart",
    "model",
    "agents",
    "skill",
    "memory",
    "bench",
    "telemetry",
    "config",
    "eval",
    "optimize",
}

# Environment opt-outs (any truthy value disables the check):
# - ``OPENJARVIS_NO_UPDATE_CHECK=1`` — project-specific
# - ``CI=true`` — set by every major CI provider, suppresses by default
_OPT_OUT_ENV_VARS = ("OPENJARVIS_NO_UPDATE_CHECK",)


def _check_disabled() -> bool:
    """Return True when the user has opted out of update checks."""
    for name in _OPT_OUT_ENV_VARS:
        raw = os.environ.get(name, "")
        if raw and raw.strip().lower() not in ("", "0", "false", "no", "off"):
            return True
    # CI defaults to skipping. Users in CI can override with
    # ``OPENJARVIS_NO_UPDATE_CHECK=0`` if they want the nudge anyway.
    if os.environ.get("CI", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    return _config_disabled()


def _config_disabled() -> bool:
    """Return True if config.toml has ``[updates] auto_update = false``.

    On a malformed config we conservatively return ``True`` — if the user
    tried to express an opt-out and the file has a typo, we should not
    silently flip back to auto-checking against their intent.
    """
    path = _config_path()
    if not path.exists():
        return False
    try:
        import tomllib
    except ImportError:  # Python 3.10
        try:
            import tomli as tomllib  # type: ignore[no-redef]
        except ImportError:
            logger.debug("tomli not available, skipping config opt-out check")
            return False
    try:
        with open(path, "rb") as f:
            config = tomllib.load(f)
    except OSError as exc:
        logger.debug("config read failed: %s", exc)
        return False
    except tomllib.TOMLDecodeError as exc:
        logger.debug("config malformed at %s: %s — treating as opt-out", path, exc)
        return True
    return not config.get("updates", {}).get("auto_update", True)


def check_for_updates(command_name: str) -> None:
    """Print a message if a newer version is available. Best-effort, never raises.

    Honors ``OPENJARVIS_NO_UPDATE_CHECK=1`` and ``CI=true`` — any
    truthy value (``1``, ``true``, ``yes``, ``on``) disables both the
    PyPI poll and the banner. See ``_check_disabled`` for the full list.
    """
    if command_name not in _CHECK_COMMANDS:
        return
    if _check_disabled():
        return
    try:
        _do_check()
    except Exception:
        pass


def _do_check() -> None:
    import ultron

    current = ultron.__version__
    # A source-build placeholder is not an old release. Comparing it with PyPI
    # creates a permanent upgrade prompt even when Git is already up to date.
    if "unknown" in current.lower():
        return
    latest = _get_latest_version(current)
    if latest is None:
        return

    from packaging.version import InvalidVersion, Version

    try:
        if Version(latest) > Version(current):
            from ultron.cli._install_detect import detect_install

            cmd = detect_install().upgrade_command
            alternative = (
                "" if cmd == "ultron self-update" else "Or run: ultron self-update\n"
            )
            sys.stderr.write(
                f"\033[33mA new version of Ultron is available "
                f"(v{current} → v{latest})\n"
                f"Update: {cmd}\n"
                f"{alternative}\033[0m\n"
            )
    except InvalidVersion:
        pass


def update_state(current: str | None = None) -> dict[str, object]:
    """What the desktop and the HUD show about updates: no printing, never raises.

    A source build and an opted-out user get an honest ``available: false`` rather
    than a prompt they cannot act on — ``0.0.0+unknown`` is not an old release, and
    comparing it with a real one would nag forever. The command comes from the same
    install detection ``ultron self-update`` uses, so the advice matches the machine.
    """
    import ultron

    now = current or ultron.__version__
    state: dict[str, object] = {
        "current": now,
        "latest": None,
        "available": False,
        "command": "",
    }
    if "unknown" in now.lower() or _check_disabled():
        return state
    latest = _get_latest_version(now)
    if latest is None:
        return state
    state["latest"] = latest
    try:
        from packaging.version import InvalidVersion, Version

        newer = Version(latest) > Version(now)
    except (InvalidVersion, TypeError):
        newer = False
    if newer:
        from ultron.cli._install_detect import detect_install

        state["available"] = True
        state["command"] = detect_install().upgrade_command
    return state


def _get_latest_version(current: str) -> str | None:
    """Return the latest stable release of this repository, from cache or GitHub.

    Returns ``None`` on network/parse failures rather than caching a stale
    or empty result. Dev/pre-release versions (``.devN``, ``aN``, ``bN``,
    ``rcN``) are filtered out so users on a stable release are not nudged
    to a rolling autotag build — they can still opt in via ``--pre``.
    """
    try:
        if _CACHE_PATH.exists():
            data = json.loads(_CACHE_PATH.read_text())
            last_check = data.get("last_check", 0)
            if time.time() - last_check < _CACHE_TTL:
                cached = data.get("latest_version")
                return cached or None
    except Exception:
        pass

    latest = _fetch_latest_stable()
    if not latest:
        return None

    try:
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_PATH.write_text(
            json.dumps(
                {
                    "last_check": time.time(),
                    "latest_version": latest,
                    "current_version": current,
                }
            )
        )
    except Exception:
        pass

    return latest


def _fetch_latest_stable() -> str | None:
    """The highest stable release of this repository, or ``None``.

    Drafts and prereleases are skipped, and so is every tag that is not a version
    of this app: the repository also publishes ``android-*`` releases, and those
    are not something a desktop user can install. A rate-limited or offline API
    is a silent ``None`` — no nudge is better than a wrong one.
    """
    try:
        import urllib.request

        # The URL is the literal above; urllib's file:// support cannot be reached.
        # nosemgrep: dynamic-urllib-use-detected
        with urllib.request.urlopen(_RELEASES_URL, timeout=4) as resp:  # noqa: S310
            releases = json.loads(resp.read())
    except Exception as exc:
        logger.debug("Release poll failed: %s", exc)
        return None
    if not isinstance(releases, list):
        return None

    found = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        if release.get("prerelease"):
            continue
        match = _RELEASE_TAG.match(str(release.get("tag_name") or ""))
        if match:
            found.append(tuple(int(part) for part in match.group(1).split(".")))
    return ".".join(str(part) for part in max(found)) if found else None
