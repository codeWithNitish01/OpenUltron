"""Tests for the post-command "new version available" hint."""

from __future__ import annotations

import io
import json
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from ultron.cli import _version_check
from ultron.cli._version_check import (
    _check_disabled,
    _config_disabled,
    _fetch_latest_stable,
    _get_latest_version,
    check_for_updates,
    update_state,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    for v in ("OPENJARVIS_NO_UPDATE_CHECK", "CI", "OPENJARVIS_CONFIG"):
        monkeypatch.delenv(v, raising=False)
    # Point config + cache at empty tmp paths so tests don't see the
    # developer's real ~/.openjarvis state.
    monkeypatch.setenv("OPENJARVIS_CONFIG", str(tmp_path / "no-config.toml"))
    monkeypatch.setattr(_version_check, "_CACHE_PATH", tmp_path / "version-check.json")


def _releases(*tags: str, **flags: bool) -> io.BytesIO:
    """Build a minimal GitHub releases payload, newest first.

    ``flags`` apply to every entry, e.g. ``_releases("v1.0.0", draft=True)``.
    """
    payload = [{"tag_name": tag, **flags} for tag in tags]
    return io.BytesIO(json.dumps(payload).encode())


def _served(body: io.BytesIO):
    """Patch the poll to answer with ``body``, as the GitHub API would."""
    return patch("urllib.request.urlopen", return_value=_FakeResponse(body.getvalue()))


class _FakeResponse:
    """Context-manager-able stand-in for urllib's response."""

    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc) -> None:
        pass

    def read(self) -> bytes:
        return self._body


class TestCheckDisabled:
    def test_default_not_disabled(self):
        assert _check_disabled() is False

    @pytest.mark.parametrize("value", ["1", "true", "yes", "on", "anything"])
    def test_ultron_no_update_check_disables(self, monkeypatch, value):
        monkeypatch.setenv("OPENJARVIS_NO_UPDATE_CHECK", value)
        assert _check_disabled() is True

    @pytest.mark.parametrize("value", ["", "0", "false", "no", "off"])
    def test_falsy_does_not_disable(self, monkeypatch, value):
        monkeypatch.setenv("OPENJARVIS_NO_UPDATE_CHECK", value)
        assert _check_disabled() is False

    def test_ci_env_disables_by_default(self, monkeypatch):
        monkeypatch.setenv("CI", "true")
        assert _check_disabled() is True

    def test_ci_false_does_not_disable(self, monkeypatch):
        monkeypatch.setenv("CI", "false")
        assert _check_disabled() is False


class TestConfigDisabled:
    def test_missing_file_not_disabled(self):
        assert _config_disabled() is False

    def test_auto_update_false_disables(self, monkeypatch, tmp_path):
        cfg = tmp_path / "config.toml"
        cfg.write_text("[updates]\nauto_update = false\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _config_disabled() is True

    def test_auto_update_true_does_not_disable(self, monkeypatch, tmp_path):
        cfg = tmp_path / "config.toml"
        cfg.write_text("[updates]\nauto_update = true\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _config_disabled() is False

    def test_updates_section_absent_does_not_disable(self, monkeypatch, tmp_path):
        cfg = tmp_path / "config.toml"
        cfg.write_text("[other]\nkey = 1\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _config_disabled() is False

    def test_malformed_toml_treated_as_optout(self, monkeypatch, tmp_path):
        """A typo in the user's config must not silently re-enable updates.

        Conservative: if the user touched the file at all, assume they meant
        to opt out and would rather see no nudge than the wrong behavior.
        """
        cfg = tmp_path / "config.toml"
        cfg.write_text("[updates\nauto_update = false\n")  # missing ]
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _config_disabled() is True

    def test_openjarvis_config_env_override(self, monkeypatch, tmp_path):
        """OPENJARVIS_CONFIG should redirect the lookup, matching core.config."""
        cfg = tmp_path / "alt.toml"
        cfg.write_text("[updates]\nauto_update = false\n")
        monkeypatch.setenv("OPENJARVIS_CONFIG", str(cfg))
        assert _check_disabled() is True


class TestFetchLatestStable:
    def test_picks_the_highest_desktop_release(self):
        body = _releases(
            "android-v2.0.0",
            "ultron-v1.1.0",
            "v1.0.4",
            "ultron-v1.2.0",
            "not-a-release",
        )
        with _served(body):
            assert _fetch_latest_stable() == "1.2.0"

    def test_an_android_release_is_never_offered(self):
        """The repository also ships ``android-*``; a desktop user cannot install it."""
        with _served(_releases("android-v9.9.9")):
            assert _fetch_latest_stable() is None

    def test_skips_drafts_and_prereleases(self):
        payload = json.loads(
            _releases("ultron-v1.1.0", "ultron-v1.2.0", "ultron-v1.3.0").getvalue()
        )
        # The newest two are either a draft or a prerelease, so 1.1.0 answers.
        payload[1]["draft"] = True
        payload[2]["prerelease"] = True
        with _served(io.BytesIO(json.dumps(payload).encode())):
            assert _fetch_latest_stable() == "1.1.0"

    def test_skips_tags_that_are_not_versions(self):
        with _served(_releases("nightly", "v1.0", "v1.0.0.1", "v1.0.0")):
            assert _fetch_latest_stable() == "1.0.0"

    def test_no_releases_at_all_is_none(self):
        with _served(_releases()):
            assert _fetch_latest_stable() is None

    def test_an_unexpected_payload_is_none(self):
        """A rate-limit body is a dict, not a list: no nudge beats a wrong one."""
        with _served(io.BytesIO(json.dumps({"message": "rate limited"}).encode())):
            assert _fetch_latest_stable() is None

    def test_network_error_returns_none(self):
        with patch("urllib.request.urlopen", side_effect=OSError("offline")):
            assert _fetch_latest_stable() is None


class TestGetLatestVersion:
    def test_fresh_cache_short_circuits_network(self, tmp_path):
        cache = _version_check._CACHE_PATH
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps({"last_check": time.time(), "latest_version": "9.9.9"})
        )
        with patch("urllib.request.urlopen") as mock_open:
            assert _get_latest_version("1.0.0") == "9.9.9"
            mock_open.assert_not_called()

    def test_stale_cache_refetches(self, tmp_path):
        cache = _version_check._CACHE_PATH
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps({"last_check": time.time() - 999_999, "latest_version": "0.0.1"})
        )
        with _served(_releases("ultron-v1.2.3")):
            assert _get_latest_version("1.0.0") == "1.2.3"

    def test_no_release_is_not_cached(self, tmp_path):
        """An empty answer must not stop the next check from asking again."""
        cache = _version_check._CACHE_PATH
        with _served(_releases("android-v9.9.9")):
            assert _get_latest_version("1.0.0") is None
        assert not cache.exists(), "an empty answer must not be written to cache"

    def test_cached_empty_string_returns_none(self, tmp_path):
        """A previously-cached empty string from older builds must not crash."""
        cache = _version_check._CACHE_PATH
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"last_check": time.time(), "latest_version": ""}))
        with patch("urllib.request.urlopen") as mock_open:
            assert _get_latest_version("1.0.0") is None
            mock_open.assert_not_called()


class TestUpdateState:
    """What the HUD and the tray show. It never prints, never raises."""

    def test_a_newer_release_is_offered_with_the_install_command(self, monkeypatch):
        monkeypatch.setattr(_version_check, "_get_latest_version", lambda _c: "1.2.0")
        monkeypatch.setattr(
            "ultron.cli._install_detect.detect_install",
            lambda: SimpleNamespace(upgrade_command="ultron self-update"),
        )
        state = update_state("1.1.0")
        assert state == {
            "current": "1.1.0",
            "latest": "1.2.0",
            "available": True,
            "command": "ultron self-update",
        }

    @pytest.mark.parametrize("latest", ["1.1.0", "1.0.9"])
    def test_the_same_or_an_older_release_is_not_offered(self, monkeypatch, latest):
        monkeypatch.setattr(_version_check, "_get_latest_version", lambda _c: latest)
        state = update_state("1.1.0")
        assert state["latest"] == latest
        assert state["available"] is False and state["command"] == ""

    def test_no_answer_is_not_an_update(self, monkeypatch):
        monkeypatch.setattr(_version_check, "_get_latest_version", lambda _c: None)
        assert update_state("1.1.0")["available"] is False

    def test_an_unparseable_latest_version_does_not_raise(self, monkeypatch):
        monkeypatch.setattr(_version_check, "_get_latest_version", lambda _c: "1.2.x")
        assert update_state("1.1.0")["available"] is False

    @pytest.mark.parametrize(
        "current", ["0.0.0+unknown", "0.0.1.dev1+unknown.gc1af3c94"]
    )
    def test_a_source_build_is_never_nagged(self, monkeypatch, current):
        """``0.0.0+unknown`` is not an old release, so it must not poll either."""
        with patch("ultron.cli._version_check._get_latest_version") as latest:
            state = update_state(current)
        latest.assert_not_called()
        assert state["available"] is False and state["latest"] is None

    def test_a_user_who_opted_out_is_not_nagged(self, monkeypatch):
        monkeypatch.setenv("OPENJARVIS_NO_UPDATE_CHECK", "1")
        with patch("ultron.cli._version_check._get_latest_version") as latest:
            assert update_state("1.1.0")["available"] is False
        latest.assert_not_called()

    def test_ci_is_not_nagged(self, monkeypatch):
        monkeypatch.setenv("CI", "true")
        with patch("ultron.cli._version_check._get_latest_version") as latest:
            assert update_state("1.1.0")["available"] is False
        latest.assert_not_called()


class TestCheckForUpdates:
    @pytest.mark.parametrize(
        "version", ["0.0.0+unknown", "0.0.1.dev1+unknown.gc1af3c94"]
    )
    def test_unknown_source_version_never_prompts_or_fetches(
        self, monkeypatch, version
    ):
        monkeypatch.setattr("ultron.__version__", version)
        with patch("ultron.cli._version_check._get_latest_version") as latest:
            _version_check._do_check()
        latest.assert_not_called()

    @patch("ultron.cli._version_check._do_check")
    def test_runs_for_ask_command(self, mock_do):
        check_for_updates("ask")
        mock_do.assert_called_once()

    @patch("ultron.cli._version_check._do_check")
    def test_runs_for_doctor_command(self, mock_do):
        """Widened list: doctor wasn't checked before."""
        check_for_updates("doctor")
        mock_do.assert_called_once()

    @patch("ultron.cli._version_check._do_check")
    def test_skips_unknown_command(self, mock_do):
        check_for_updates("_bootstrap")
        mock_do.assert_not_called()

    @patch("ultron.cli._version_check._do_check")
    def test_ci_env_short_circuits_widely(self, mock_do, monkeypatch):
        monkeypatch.setenv("CI", "1")
        check_for_updates("ask")
        mock_do.assert_not_called()

    @patch(
        "ultron.cli._version_check._do_check",
        side_effect=Exception("boom"),
    )
    def test_exception_in_do_check_never_propagates(self, mock_do):
        # Best-effort: a broken check must not break the user's command.
        check_for_updates("ask")
        mock_do.assert_called_once()
