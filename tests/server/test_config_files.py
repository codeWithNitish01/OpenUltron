"""Tests for the HUD Advanced section: config_files + /v1/ultron/advanced routes."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import config_files


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(config_files, "config_dir", lambda: tmp_path)
    return tmp_path


class TestListFiles:
    def test_lists_known_files_without_contents(self, home: Path) -> None:
        (home / "cloud-keys.json").write_text("x", encoding="utf-8")
        (home / "config.toml").write_text("a = 1\n", encoding="utf-8")
        items = config_files.list_files()
        names = [i["name"] for i in items]
        assert "cloud-keys.env" in names
        assert "config.toml" in names
        cfg = next(i for i in items if i["name"] == "config.toml")
        assert cfg["exists"] is True
        assert cfg["size"] == (home / "config.toml").stat().st_size > 0
        assert "text" not in cfg
        missing = next(i for i in items if i["name"] == "cloud-keys.env")
        assert missing["exists"] is False
        assert missing["size"] == 0


class TestReadFile:
    def test_redacts_secret_lines(self, home: Path) -> None:
        (home / "cloud-keys.env").write_text(
            "ULTRON_PROVIDER=custom\n"
            "ULTRON_API_KEY=sk-super-secret-123456\n"
            "OPENAI_API_KEY=sk-openai-secret\n"
            "OMNIROUTE_LOCAL_FALLBACK=qwen3:4b\n",
            encoding="utf-8",
        )
        out = config_files.read_file("cloud-keys.env")
        assert out["exists"] is True
        assert out["redacted"] is True
        assert "sk-super-secret-123456" not in out["text"]
        assert "sk-openai-secret" not in out["text"]
        assert "ULTRON_PROVIDER=custom" in out["text"]
        assert "OMNIROUTE_LOCAL_FALLBACK=qwen3:4b" in out["text"]
        assert "ULTRON_API_KEY=" in out["text"]

    def test_redacts_env_secret_values_anywhere(self, home: Path, monkeypatch) -> None:
        monkeypatch.setenv("SOME_TOKEN", "tok-abcdefgh12345")
        (home / "desktop.log").write_text(
            "line with tok-abcdefgh12345 inside\n", encoding="utf-8"
        )
        out = config_files.read_file("desktop.log")
        assert "tok-abcdefgh12345" not in out["text"]
        assert out["redacted"] is True

    def test_redacts_bearer_tokens(self, home: Path) -> None:
        (home / "desktop.log").write_text(
            "Authorization: Bearer abc123def456\n", encoding="utf-8"
        )
        out = config_files.read_file("desktop.log")
        assert "abc123def456" not in out["text"]

    def test_unknown_name_raises(self, home: Path) -> None:
        with pytest.raises(KeyError):
            config_files.read_file("../../secret.txt")

    def test_missing_file_is_reported_not_raised(self, home: Path) -> None:
        out = config_files.read_file("desktop.json")
        assert out["exists"] is False
        assert out["text"] == ""

    def test_large_log_keeps_tail_and_marks_truncated(self, home: Path) -> None:
        (home / "desktop.log").write_text(
            "old line\n" * 50 + "NEWEST LINE\n", encoding="utf-8"
        )
        out = config_files.read_file("desktop.log", max_bytes=20)
        assert out["truncated"] is True
        assert "NEWEST LINE" in out["text"]


class TestAdvancedRoutes:
    def _client(self) -> TestClient:
        from ultron.server import ultron_brain as b

        app = FastAPI()
        app.include_router(b.ultron_router)
        return TestClient(app, base_url="http://127.0.0.1:8010")

    def test_advanced_returns_models_tools_files_settings(self, home: Path) -> None:
        (home / "config.toml").write_text("x = 1\n", encoding="utf-8")
        r = self._client().get("/v1/ultron/advanced")
        assert r.status_code == 200
        data = r.json()
        assert set(data) >= {"models", "tools", "files", "config_dir", "settings"}
        assert data["config_dir"] == str(home)
        assert len(data["tools"]) > 0
        assert all(
            {"name", "description", "group", "on"} <= set(t) for t in data["tools"]
        )
        assert any(f["name"] == "config.toml" and f["exists"] for f in data["files"])
        assert "local_model" in data["models"]
        assert "local_url" in data["models"]
        assert "hud_storage" in data["settings"]

    def test_advanced_file_route_redacts_and_404s_unknown(self, home: Path) -> None:
        (home / "cloud-keys.env").write_text(
            "OPENAI_API_KEY=sk-1234567890abcdef\n", encoding="utf-8"
        )
        client = self._client()
        ok = client.get("/v1/ultron/advanced/files/cloud-keys.env")
        assert ok.status_code == 200
        assert ok.json()["exists"] is True
        assert "sk-1234567890abcdef" not in ok.json()["text"]
        assert ok.json()["redacted"] is True

        bad = client.get("/v1/ultron/advanced/files/whatever.txt")
        assert bad.status_code == 404
