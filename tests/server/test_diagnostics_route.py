"""`/v1/ultron/diagnostics/report` — what the HUD's Copy diagnostics button receives."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.core import diagnostics
from ultron.server import ultron_brain as b


def _client(monkeypatch, tmp_path):
    monkeypatch.setattr(b, "_check", lambda *a, **k: None)
    monkeypatch.setattr(diagnostics.paths, "get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(
        diagnostics.paths, "get_config_path", lambda: tmp_path / "config.toml"
    )
    monkeypatch.setattr(diagnostics.Path, "home", classmethod(lambda cls: tmp_path))
    app = FastAPI()
    app.include_router(b.ultron_router)
    return TestClient(app)


def test_the_route_returns_a_redacted_report(monkeypatch, tmp_path):
    (tmp_path / "server.log").write_text("key sk-abcdefghijklmnopqrstuvwxyz012345\n")
    web = _client(monkeypatch, tmp_path)

    report = web.get("/v1/ultron/diagnostics/report").json()["report"]

    assert "version:" in report
    assert "sk-abcdefghijklmnopqrstuvwxyz012345" not in report
    assert "[REDACTED:api_key]" in report


def test_the_lines_parameter_bounds_the_tail(monkeypatch, tmp_path):
    (tmp_path / "desktop.log").write_text("\n".join(f"line {i}" for i in range(100)))
    web = _client(monkeypatch, tmp_path)

    report = web.get("/v1/ultron/diagnostics/report", params={"lines": 2}).json()[
        "report"
    ]

    assert "line 99" in report
    assert "line 90" not in report


def test_an_absurd_line_count_cannot_read_the_whole_log(monkeypatch, tmp_path):
    (tmp_path / "desktop.log").write_text("\n".join(f"line {i}" for i in range(1000)))
    web = _client(monkeypatch, tmp_path)

    params = {"lines": 100000}
    report = web.get("/v1/ultron/diagnostics/report", params=params).json()["report"]

    assert len(report.splitlines()) <= 1000
