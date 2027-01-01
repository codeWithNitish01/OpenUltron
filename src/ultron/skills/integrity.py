"""Skill package integrity — transport validation and sha256 verification.

Trust model (read before relying on this):

- A sha256 taken from the *same* index that named the download only proves
  the downloaded bytes are consistent with that index. It does **not** prove
  authenticity: whoever can tamper with the index can tamper with the hash.
  Authenticity requires an authenticated index (signed, or fetched over
  HTTPS from a trusted origin) or a hash obtained out of band. What the
  check does buy: detection of a tampered/mirrored package, a compromised
  CDN/mirror serving different bytes than the index describes, and local
  modification of a cached package between sync and install.
- Skills with no expected hash install as *unverified*
  (trust-on-first-use) with a loud warning, unless the caller passes
  ``require_integrity=True``. Their computed hash is recorded in the
  ``.source`` sidecar so later modification is at least detectable via
  :func:`verify_installed_skill` — noting that someone who can rewrite the
  installed skill can usually rewrite the sidecar too, so this is
  tamper-evidence against partial/accidental change, not a signature.
- Transport: skill sources must use HTTPS or SSH. Plain ``http://``,
  ``git://``, ``file://``, ``ext::`` and bare paths are refused, because
  skill content can carry shell/code steps and a MITM or a tampered cache
  ``origin`` must not be able to substitute it. Local development sources
  (loopback HTTP, ``file://``, local paths) require an explicit opt-in
  (``allow_insecure_local=True`` or the
  ``ULTRON_ALLOW_INSECURE_LOCAL_SKILL_SOURCES=1`` environment variable);
  even then, non-local HTTP is refused.

Package digest (v1): sha256 over every regular file under the package
directory, sorted by relative POSIX path, feeding
``file\\0<relpath>\\0<size>\\0<bytes>\\0`` per file. The top-level
``.source`` sidecar and any ``.git`` component are excluded, so an
installed skill can be re-verified against the hash recorded at install
time. Empty directories do not affect the digest. Symlinks and special
files are rejected rather than followed.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ultron.skills.index import SkillIndexEntry

#: Environment opt-in for local-development skill sources.
ALLOW_INSECURE_LOCAL_ENV = "ULTRON_ALLOW_INSECURE_LOCAL_SKILL_SOURCES"

_MAX_PACKAGE_FILES = 10_000
_MAX_SOURCE_SIDECAR_BYTES = 64 * 1024
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SCP_LIKE_RE = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:.+")
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class IntegrityError(ValueError):
    """Raised when a skill source or package fails integrity checks."""


def insecure_local_allowed(explicit: bool = False) -> bool:
    """Return True if local-dev skill sources were explicitly opted into."""
    if explicit:
        return True
    return os.environ.get(ALLOW_INSECURE_LOCAL_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def validate_skill_source_url(url: str, *, allow_insecure_local: bool = False) -> str:
    """Validate a skill source URL, returning it unchanged.

    Allows ``https://``, ``ssh://``, ``git+ssh://`` and scp-like
    ``git@host:path``. Refuses everything else — notably ``http://``,
    ``git://``, ``file://``, ``ext::`` transport helpers, bare paths,
    leading-dash option injection, and HTTPS URLs carrying credentials.
    With *allow_insecure_local*, loopback HTTP, ``file://`` URLs and local
    paths are also allowed (local development only); non-local HTTP stays
    refused.
    """
    if not isinstance(url, str) or not url or url != url.strip():
        raise IntegrityError(f"Invalid skill source URL: {url!r}")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        raise IntegrityError(f"Skill source URL contains whitespace/control: {url!r}")
    if url.startswith("-"):
        raise IntegrityError(f"Skill source URL looks like an option: {url!r}")

    allow_local = insecure_local_allowed(allow_insecure_local)

    if "://" not in url:
        if _SCP_LIKE_RE.match(url):
            return url
        if allow_local and "::" not in url:
            return url  # local path, explicit dev opt-in
        raise IntegrityError(
            f"Refusing skill source {url!r}: expected an https:// or ssh "
            "URL (local paths require the local-dev opt-in)"
        )

    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()

    if scheme in {"ssh", "git+ssh"}:
        if not host:
            raise IntegrityError(f"Skill source URL has no host: {url!r}")
        return url
    if scheme == "https":
        if not host:
            raise IntegrityError(f"Skill source URL has no host: {url!r}")
        if parts.username or parts.password:
            raise IntegrityError(
                "Refusing skill source URL with embedded credentials; "
                "use a credential helper or SSH instead"
            )
        return url
    if scheme == "http" and allow_local and host in _LOCAL_HOSTS:
        return url
    if scheme == "file" and allow_local and host in {"", "localhost"}:
        return url
    raise IntegrityError(
        f"Refusing insecure skill source {url!r}: skill downloads require "
        "https:// or ssh (loopback http/file sources need the explicit "
        f"local-dev opt-in, e.g. {ALLOW_INSECURE_LOCAL_ENV}=1)"
    )


def compute_package_sha256(root: str | Path) -> str:
    """Return the v1 package digest for the skill directory *root*.

    Raises :class:`IntegrityError` for symlinks, special files, or
    implausibly large packages instead of following/hashing them.
    """
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise IntegrityError(f"Skill package is not a directory: {root}")

    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if ".git" in rel.parts or rel.as_posix() == ".source":
            continue
        if path.is_symlink():
            raise IntegrityError(
                f"Skill package contains a symlink, refusing to hash: {rel}"
            )
        if path.is_dir():
            continue
        if not path.is_file():
            raise IntegrityError(
                f"Skill package contains a special file, refusing to hash: {rel}"
            )
        files.append(path)
        if len(files) > _MAX_PACKAGE_FILES:
            raise IntegrityError(
                f"Skill package has more than {_MAX_PACKAGE_FILES} files"
            )

    digest = hashlib.sha256()
    for path in files:
        rel = path.relative_to(root).as_posix()
        size = path.stat().st_size
        digest.update(b"file\0")
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(size).encode("ascii"))
        digest.update(b"\0")
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()


def verify_package_sha256(root: str | Path, expected: str) -> str:
    """Verify *root* against *expected* sha256, returning the actual digest.

    Fails closed: a missing or malformed expected hash (including legacy
    placeholders such as ``"abc123"``) is an error, never a pass.
    """
    if not expected or not _SHA256_RE.match(expected.strip()):
        raise IntegrityError(
            "Skill integrity check requires a full 64-hex sha256; "
            f"got {expected!r}. Refusing to treat this as verified."
        )
    actual = compute_package_sha256(root)
    if not hmac.compare_digest(actual, expected.strip().lower()):
        raise IntegrityError(
            "Skill package sha256 mismatch (possible tampering or a "
            f"stale index): expected {expected.strip().lower()}, "
            f"downloaded package hashes to {actual}. Refusing to install."
        )
    return actual


def verify_index_entry(
    entry: "SkillIndexEntry",
    package_dir: str | Path,
    *,
    allow_unverified: bool = False,
    allow_insecure_local: bool = False,
) -> str:
    """Verify a downloaded package against its skill-index entry.

    The entry's ``source`` must not name an insecure transport, and its
    ``sha256`` must match the package bytes. A missing hash is refused
    unless *allow_unverified* makes the trust-on-first-use choice
    explicit. Returns the actual package digest either way.
    """
    source = (entry.source or "").strip()
    if "://" in source or source.startswith("-"):
        validate_skill_source_url(source, allow_insecure_local=allow_insecure_local)
    if not entry.sha256:
        if not allow_unverified:
            raise IntegrityError(
                f"Skill index entry {entry.name!r} carries no sha256; "
                "refusing to install unverified (pass "
                "allow_unverified=True only for explicit trust-on-first-use)"
            )
        return compute_package_sha256(package_dir)
    return verify_package_sha256(package_dir, entry.sha256)


def verify_installed_skill(skill_dir: str | Path) -> bool:
    """Re-verify an installed skill against its recorded ``.source`` hash.

    Returns True on match; raises :class:`IntegrityError` when no hash was
    recorded, the sidecar is malformed, or the installed bytes changed.
    """
    skill_dir = Path(skill_dir)
    sidecar = skill_dir / ".source"
    try:
        raw = sidecar.read_bytes()
    except OSError as exc:
        raise IntegrityError(
            f"No .source provenance in {skill_dir}; cannot re-verify"
        ) from exc
    if len(raw) > _MAX_SOURCE_SIDECAR_BYTES:
        raise IntegrityError(f".source sidecar in {skill_dir} is oversized")
    try:
        import tomllib
    except ModuleNotFoundError:  # pragma: no cover - py<3.11 fallback
        import tomli as tomllib  # type: ignore[no-redef]
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise IntegrityError(
            f"Malformed .source sidecar in {skill_dir}: {exc}"
        ) from exc
    recorded = data.get("installed_sha256", "")
    if not isinstance(recorded, str) or not recorded:
        raise IntegrityError(
            f"Installed skill {skill_dir} has no recorded installed_sha256; "
            "reinstall to record one before relying on re-verification"
        )
    verify_package_sha256(skill_dir, recorded)
    return True


__all__ = [
    "ALLOW_INSECURE_LOCAL_ENV",
    "IntegrityError",
    "compute_package_sha256",
    "insecure_local_allowed",
    "validate_skill_source_url",
    "verify_index_entry",
    "verify_installed_skill",
    "verify_package_sha256",
]
