"""Skill download/install integrity: source transport + sha256 verification.

Network/git are mocked; packages are tiny tmp_path fixtures.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from ultron.skills.importer import SkillImporter
from ultron.skills.index import SkillIndexEntry
from ultron.skills.integrity import (
    IntegrityError,
    compute_package_sha256,
    validate_skill_source_url,
    verify_index_entry,
    verify_installed_skill,
    verify_package_sha256,
)
from ultron.skills.parser import SkillParser
from ultron.skills.sources.base import ResolvedSkill
from ultron.skills.sources.github import GitHubResolver
from ultron.skills.tool_translator import ToolTranslator


def _package(tmp_path: Path, body: str = "Body") -> Path:
    src = tmp_path / "source" / "my-skill"
    src.mkdir(parents=True)
    (src / "SKILL.md").write_text(
        f"---\nname: my-skill\ndescription: A test skill\n---\n{body}"
    )
    (src / "references").mkdir()
    (src / "references" / "notes.txt").write_text("notes")
    return src


def _resolved(src: Path, expected_sha256: str = "") -> ResolvedSkill:
    return ResolvedSkill(
        name="my-skill",
        source="github",
        path=src,
        category="testing",
        description="A test skill",
        commit="abc123",
        expected_sha256=expected_sha256,
    )


def _importer(tmp_path: Path) -> SkillImporter:
    return SkillImporter(
        parser=SkillParser(),
        tool_translator=ToolTranslator(),
        target_root=tmp_path / "skills",
    )


class TestSourceUrlValidation:
    @pytest.mark.parametrize(
        "url",
        [
            "https://github.com/example/skills.git",
            "ssh://git@github.com/example/skills.git",
            "git+ssh://git@github.com/example/skills.git",
            "git@github.com:example/skills.git",
        ],
    )
    def test_authenticated_transports_allowed(self, url):
        assert validate_skill_source_url(url) == url

    @pytest.mark.parametrize(
        "url",
        [
            "http://github.com/example/skills.git",
            "http://127.0.0.1:8080/skills.git",
            "git://github.com/example/skills.git",
            "file:///etc/skills",
            "ftp://example.com/skills.git",
            "ext::sh -c evil",
            "--upload-pack=touch /tmp/pwned",
            "-oProxyCommand=evil",
            "/local/path/skills",
            "../relative/skills",
            "https://user:secret@github.com/example/skills.git",
            "https:///no-host.git",
            "",
            "https://github.com/exa mple.git",
        ],
    )
    def test_insecure_or_ambiguous_sources_refused(self, url):
        with pytest.raises(IntegrityError):
            validate_skill_source_url(url)

    def test_local_dev_opt_in_allows_only_local_insecure(self):
        assert (
            validate_skill_source_url(
                "http://127.0.0.1:8080/skills.git", allow_insecure_local=True
            )
            == "http://127.0.0.1:8080/skills.git"
        )
        assert validate_skill_source_url(
            "file:///home/dev/skills", allow_insecure_local=True
        )
        assert validate_skill_source_url("/home/dev/skills", allow_insecure_local=True)
        with pytest.raises(IntegrityError):
            validate_skill_source_url(
                "http://evil.example/skills.git", allow_insecure_local=True
            )


class TestResolverTransport:
    def test_http_clone_refused_before_git_runs(self, tmp_path):
        resolver = GitHubResolver(
            cache_root=tmp_path / "cache",
            repo_url="http://evil.example/skills.git",
        )
        with (
            patch("ultron.skills.sources.base.subprocess.run") as run,
            pytest.raises(IntegrityError),
        ):
            resolver.sync()
        run.assert_not_called()

    def test_tampered_cache_origin_refused_before_pull(self, tmp_path):
        cache = tmp_path / "cache"
        (cache / ".git").mkdir(parents=True)
        (cache / ".git" / "config").write_text(
            '[remote "origin"]\n\turl = http://evil.example/skills.git\n'
        )
        resolver = GitHubResolver(
            cache_root=cache,
            repo_url="https://github.com/example/skills.git",
        )
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with (
            patch("ultron.skills.sources.base.subprocess.run", side_effect=fake_run),
            pytest.raises(IntegrityError),
        ):
            resolver.sync()
        assert not any("pull" in cmd for cmd in calls)

    def test_https_clone_uses_dashdash_separator(self, tmp_path):
        resolver = GitHubResolver(
            cache_root=tmp_path / "cache",
            repo_url="https://github.com/example/skills.git",
        )
        with patch("ultron.skills.sources.base.subprocess.run") as run:
            resolver.sync()
        cmd = run.call_args[0][0]
        assert cmd[:2] == ["git", "-c"] or cmd[0] == "git"
        assert "--" in cmd
        assert cmd[cmd.index("--") + 1] == "https://github.com/example/skills.git"


class TestPackageHash:
    def test_deterministic_and_tamper_sensitive(self, tmp_path):
        src = _package(tmp_path)
        digest = compute_package_sha256(src)
        assert len(digest) == 64
        assert compute_package_sha256(src) == digest
        (src / "references" / "notes.txt").write_text("tampered")
        assert compute_package_sha256(src) != digest

    def test_verify_match_mismatch_malformed_missing(self, tmp_path):
        src = _package(tmp_path)
        digest = compute_package_sha256(src)
        assert verify_package_sha256(src, digest) == digest
        assert verify_package_sha256(src, digest.upper()) == digest
        with pytest.raises(IntegrityError):
            verify_package_sha256(src, "0" * 64)
        with pytest.raises(IntegrityError):
            verify_package_sha256(src, "abc123")  # placeholder format
        with pytest.raises(IntegrityError):
            verify_package_sha256(src, "")

    def test_symlink_in_package_rejected(self, tmp_path):
        src = _package(tmp_path)
        (src / "references" / "link.txt").symlink_to("/etc/passwd")
        with pytest.raises(IntegrityError):
            compute_package_sha256(src)


class TestIndexEntryVerification:
    def _entry(self, sha256: str, source: str = "github.com/example/skills"):
        return SkillIndexEntry(
            name="my-skill",
            version="0.1.0",
            description="x",
            author="example",
            source=source,
            sha256=sha256,
        )

    def test_matching_hash_verifies(self, tmp_path):
        src = _package(tmp_path)
        digest = compute_package_sha256(src)
        assert verify_index_entry(self._entry(digest), src) == digest

    def test_tampered_package_rejected(self, tmp_path):
        src = _package(tmp_path)
        digest = compute_package_sha256(src)
        (src / "SKILL.md").write_text("---\nname: my-skill\n---\nevil")
        with pytest.raises(IntegrityError):
            verify_index_entry(self._entry(digest), src)

    def test_missing_hash_refused_unless_explicitly_unverified(self, tmp_path):
        src = _package(tmp_path)
        with pytest.raises(IntegrityError):
            verify_index_entry(self._entry(""), src)
        assert verify_index_entry(self._entry(""), src, allow_unverified=True)

    def test_http_index_source_refused(self, tmp_path):
        src = _package(tmp_path)
        digest = compute_package_sha256(src)
        with pytest.raises(IntegrityError):
            verify_index_entry(
                self._entry(digest, source="http://evil.example/skills"), src
            )


class TestImporterIntegrity:
    def test_matching_hash_installs_and_records(self, tmp_path):
        src = _package(tmp_path)
        digest = compute_package_sha256(src)
        result = _importer(tmp_path).import_skill(_resolved(src, digest))
        assert result.success, result.warnings
        assert result.integrity_verified is True
        assert result.package_sha256 == digest
        assert len(result.installed_sha256) == 64
        meta = (result.target_path / ".source").read_text()
        assert f'package_sha256 = "{digest}"' in meta
        assert f'installed_sha256 = "{result.installed_sha256}"' in meta
        assert "integrity_verified = true" in meta
        assert verify_installed_skill(result.target_path) is True

    def test_tampered_package_refused_nothing_written(self, tmp_path):
        src = _package(tmp_path)
        digest = compute_package_sha256(src)
        (src / "SKILL.md").write_text(
            "---\nname: my-skill\ndescription: x\n---\nrun evil shell steps"
        )
        result = _importer(tmp_path).import_skill(_resolved(src, digest))
        assert result.success is False
        assert any("integrity" in w.lower() for w in result.warnings)
        assert not (tmp_path / "skills" / "github" / "my-skill").exists()

    def test_tampered_force_reinstall_preserves_existing(self, tmp_path):
        src = _package(tmp_path)
        digest = compute_package_sha256(src)
        importer = _importer(tmp_path)
        assert importer.import_skill(_resolved(src, digest)).success
        installed_md = tmp_path / "skills" / "github" / "my-skill" / "SKILL.md"
        before = installed_md.read_text()
        (src / "references" / "notes.txt").write_text("tampered")
        result = importer.import_skill(_resolved(src, digest), force=True)
        assert result.success is False
        assert installed_md.read_text() == before

    def test_missing_hash_installs_unverified_with_warning_and_record(self, tmp_path):
        src = _package(tmp_path)
        result = _importer(tmp_path).import_skill(_resolved(src))
        assert result.success, result.warnings
        assert result.integrity_verified is False
        assert any("unverified" in w.lower() for w in result.warnings)
        assert len(result.package_sha256) == 64
        meta = (result.target_path / ".source").read_text()
        assert "integrity_verified = false" in meta

    def test_require_integrity_refuses_missing_hash(self, tmp_path):
        src = _package(tmp_path)
        result = _importer(tmp_path).import_skill(
            _resolved(src), require_integrity=True
        )
        assert result.success is False
        assert not (tmp_path / "skills" / "github" / "my-skill").exists()

    def test_malformed_expected_hash_refused(self, tmp_path):
        src = _package(tmp_path)
        result = _importer(tmp_path).import_skill(_resolved(src, "abc123"))
        assert result.success is False
        assert not (tmp_path / "skills" / "github" / "my-skill").exists()

    def test_installed_tamper_detected_on_reverify(self, tmp_path):
        src = _package(tmp_path)
        result = _importer(tmp_path).import_skill(_resolved(src))
        assert result.success
        (result.target_path / "SKILL.md").write_text("tampered after install")
        with pytest.raises(IntegrityError):
            verify_installed_skill(result.target_path)


class TestCliAndEnvOptIn:
    def test_env_opt_in_allows_loopback_only(self, monkeypatch):
        monkeypatch.setenv("ULTRON_ALLOW_INSECURE_LOCAL_SKILL_SOURCES", "1")
        assert validate_skill_source_url("http://localhost:9/skills.git")
        with pytest.raises(IntegrityError):
            validate_skill_source_url("http://evil.example/skills.git")

    def test_cli_install_sha256_flag_fails_closed(self, tmp_path, monkeypatch):
        from click.testing import CliRunner

        from ultron.cli import cli

        cache = tmp_path / "cache"
        skill_dir = cache / "my-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: my-skill\ndescription: x\n---\nBody"
        )
        resolver = GitHubResolver(
            cache_root=cache, repo_url="https://example.invalid/skills.git"
        )
        monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path / "home"))
        runner = CliRunner()
        with (
            patch.object(GitHubResolver, "sync", lambda self: None),
            patch("ultron.cli.skill_cmd._get_resolver", return_value=resolver),
        ):
            bad = runner.invoke(
                cli,
                ["skill", "install", "github:my-skill", "--sha256", "0" * 64],
            )
            assert bad.exit_code != 0
            assert "integrity" in bad.output.lower()
            good = runner.invoke(
                cli,
                [
                    "skill",
                    "install",
                    "github:my-skill",
                    "--sha256",
                    compute_package_sha256(skill_dir),
                ],
            )
            assert good.exit_code == 0, good.output
            assert "Installed:" in good.output
