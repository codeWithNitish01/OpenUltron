"""Source resolver ABC + ResolvedSkill dataclass."""

from __future__ import annotations

import logging
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from ultron.skills.integrity import validate_skill_source_url


@dataclass(slots=True)
class ResolvedSkill:
    """A skill found in an upstream source, ready to import.

    Lightweight — does not include the full SKILL.md body.  The importer
    reads the file from *path* when actually installing.
    """

    name: str
    source: str
    path: Path
    category: str
    description: str
    commit: str
    sidecar_data: Dict[str, Any] = field(default_factory=dict)
    #: Expected package sha256 from a skill index / out-of-band source.
    #: Empty means unverified (trust-on-first-use); the importer refuses
    #: to install when this is set but does not match the package bytes.
    expected_sha256: str = ""


class SourceResolver(ABC):
    """Abstract base for a skill source resolver.

    Implementations clone or pull an upstream repo into a cache directory,
    walk the cache to find SKILL.md files, and return ResolvedSkill objects
    that the importer can install.
    """

    name: str = ""
    refresh_warning: str = ""
    #: Explicit local-dev opt-in for loopback http/file sources.
    allow_insecure_local: bool = False

    @abstractmethod
    def cache_dir(self) -> Path:
        """Where this source clones its repo."""

    @abstractmethod
    def sync(self) -> None:
        """Clone or pull the upstream repo into the cache."""

    @abstractmethod
    def list_skills(self) -> List[ResolvedSkill]:
        """Walk the cache directory and return all discoverable skills."""

    def _sync_git_cache(self, repo_url: str) -> None:
        """Refresh a usable cache best-effort; an initial clone must succeed.

        The configured URL *and* an existing cache's ``origin`` are
        validated before any network operation: skill content can carry
        shell/code steps, so plain-http/git/file/ext:: transports (MITM
        or a tampered cache origin) are refused. See
        :mod:`ultron.skills.integrity` for the trust model.
        """
        validate_skill_source_url(
            repo_url, allow_insecure_local=self.allow_insecure_local
        )
        cache = self.cache_dir()
        self.refresh_warning = ""
        if (cache / ".git").exists():
            origin = self._cache_origin_url(cache)
            if origin:
                # Fail closed even if a stale cache could be used: a
                # tampered origin means the cache itself is suspect.
                validate_skill_source_url(
                    origin, allow_insecure_local=self.allow_insecure_local
                )
            try:
                subprocess.run(
                    [
                        "git",
                        "-C",
                        str(cache),
                        "-c",
                        "protocol.ext.allow=never",
                        "pull",
                        "--ff-only",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            except subprocess.CalledProcessError:
                if not self.list_skills():
                    raise
                self.refresh_warning = (
                    f"Could not refresh {self.name}; using the existing skill "
                    "cache, which may be stale."
                )
                logging.getLogger(__name__).warning(self.refresh_warning)
        else:
            cache.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    "git",
                    "-c",
                    "protocol.ext.allow=never",
                    "clone",
                    "--",
                    repo_url,
                    str(cache),
                ],
                check=True,
            )

    @staticmethod
    def _cache_origin_url(cache: Path) -> str:
        """Return the cache repo's origin URL from ``.git/config``.

        Read directly (bounded) instead of shelling out to git. Returns
        "" when there is no readable origin; the configured URL is still
        validated, and ``git pull`` will fail on its own without one.
        """
        git_dir = cache / ".git"
        if git_dir.is_file():  # worktree/submodule pointer: "gitdir: <path>"
            try:
                pointer = git_dir.read_text(encoding="utf-8")[:4096].strip()
            except OSError:
                return ""
            if not pointer.startswith("gitdir:"):
                return ""
            target = Path(pointer[len("gitdir:") :].strip())
            git_dir = target if target.is_absolute() else cache / target
        try:
            raw = (git_dir / "config").read_bytes()[: 256 * 1024]
        except OSError:
            return ""
        in_origin = False
        for line in raw.decode("utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if stripped.startswith("["):
                in_origin = stripped.lower() in {
                    '[remote "origin"]',
                    "[remote 'origin']",
                }
                continue
            if in_origin and "=" in stripped:
                key, _, value = stripped.partition("=")
                if key.strip().lower() == "url":
                    return value.strip()
        return ""

    def resolve(self, query: str) -> List[ResolvedSkill]:
        """Filter list_skills() by name (substring match).

        Empty *query* returns all skills.
        """
        all_skills = self.list_skills()
        if not query:
            return all_skills
        q = query.lower()
        return [s for s in all_skills if q in s.name.lower()]

    def filter_by_category(self, category: str) -> List[ResolvedSkill]:
        """Return skills whose category exactly matches *category*."""
        return [s for s in self.list_skills() if s.category == category]


__all__ = ["ResolvedSkill", "SourceResolver"]
