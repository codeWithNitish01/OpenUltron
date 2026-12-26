"""Tests for the HUD Advanced section: config_files + the advanced routes.

The panel shows where Ultron keeps its state. It never shows what is inside a file:
a word list to hide secrets always misses something, so no content leaves at all.
"""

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
        (home / "config.toml").write_text("a = 1\n", encoding="utf-8")
        items = config_files.list_files()
        names = [i["name"] for i in items]
        assert "cloud-keys.env" in names
        assert "config.toml" in names
        cfg = next(i for i in items if i["name"] == "config.toml")
        assert cfg["exists"] is True
        assert cfg["size"] == (home / "config.toml").stat().st_size > 0
        assert "text" not in cfg
        assert "content" not in cfg
        missing = next(i for i in items if i["name"] == "cloud-keys.env")
        assert missing["exists"] is False
        assert missing["size"] == 0

    def test_no_item_carries_file_contents(self, home: Path) -> None:
        (home / "cloud-keys.env").write_text(
            "GOOGLE_CALENDAR_ICS=https://calendar.test/private/abc123\n",
            encoding="utf-8",
        )
        allowed = {
            "name",
            "path",
            "title",
            "description",
            "kind",
            "exists",
            "size",
            "modified",
            "modified_iso",
            "is_dir",
        }
        for item in config_files.list_files():
            assert set(item) <= allowed

    def test_the_calendar_link_never_appears(self, home: Path) -> None:
        # The link is itself a secret: whoever holds it can read the calendar.
        secret = "https://calendar.test/private/abc123"
        (home / "cloud-keys.env").write_text(
            f"GOOGLE_CALENDAR_ICS={secret}\n", encoding="utf-8"
        )
        assert secret not in repr(config_files.list_files())


class TestNoReader:
    """The viewer and its route are gone; nothing here returns file contents."""

    def test_the_module_has_no_reader(self) -> None:
        assert not hasattr(config_files, "read_file")
        assert not hasattr(config_files, "_resolved_known")
        assert not hasattr(config_files, "_redact")

    def test_the_route_is_gone(self, home: Path) -> None:
        from ultron.server import ultron_brain as b

        app = FastAPI()
        app.include_router(b.ultron_router)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        (home / "cloud-keys.env").write_text(
            "OPENAI_API_KEY=sk-123\n", encoding="utf-8"
        )
        assert client.get("/v1/ultron/advanced/files/cloud-keys.env").status_code == 404


class TestAdvancedRoute:
    def _client(self) -> TestClient:
        from ultron.server import ultron_brain as b

        app = FastAPI()
        app.include_router(b.ultron_router)
        return TestClient(app, base_url="http://127.0.0.1:8010")

    def test_advanced_returns_files_and_settings_only(self, home: Path) -> None:
        (home / "config.toml").write_text("x = 1\n", encoding="utf-8")
        r = self._client().get("/v1/ultron/advanced")
        assert r.status_code == 200
        data = r.json()
        assert set(data) == {"files", "config_dir", "settings"}
        assert data["config_dir"] == str(home)
        assert any(f["name"] == "config.toml" and f["exists"] for f in data["files"])
        assert all("text" not in f for f in data["files"])
        assert "hud_storage" in data["settings"]

    def test_models_and_tools_are_not_repeated_here(self, home: Path) -> None:
        # The Model & provider panel and the Tools menu already show these.
        data = self._client().get("/v1/ultron/advanced").json()
        assert "models" not in data
        assert "tools" not in data


class TestAdvancedIsLocalOnly:
    def _client(self) -> TestClient:
        from ultron.server import ultron_brain as b

        app = FastAPI()
        app.include_router(b.ultron_router)
        return TestClient(app, base_url="http://127.0.0.1:8010")

    def test_a_paired_phone_is_still_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A paired phone carries the key, so _check() lets it through every route.
        # These paths name this PC's home directory, so this route must say no.
        from ultron import phone_link

        key = tmp_path / "phone.key"
        key.write_text("paired-token\n", encoding="utf-8")
        monkeypatch.setattr(phone_link, "KEY", key)
        headers = {"x-forwarded-for": "100.64.0.9", phone_link.HEADER: "paired-token"}
        r = self._client().get("/v1/ultron/advanced", headers=headers)
        assert r.status_code == 403
        assert r.json()["detail"] == "Only from this PC"

    def test_an_unpaired_relayed_request_is_refused_by_check(self) -> None:
        r = self._client().get(
            "/v1/ultron/advanced", headers={"x-forwarded-for": "100.64.0.9"}
        )
        assert r.status_code == 403

    def test_a_local_request_is_served(self, home: Path) -> None:
        assert self._client().get("/v1/ultron/advanced").status_code == 200
