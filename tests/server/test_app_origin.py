"""The installed desktop app's window may call Ultron's routes; a website may not."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import ultron_brain


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("tauri://localhost", 200),  # Mac and Linux
        ("http://tauri.localhost", 200),  # Windows and Android
        ("https://tauri.localhost.evil.example", 403),
        ("https://evil.example", 403),
        ("null", 403),
    ],
)
def test_who_may_call(origin, status, monkeypatch):
    monkeypatch.setattr("ultron.server.app_tracker.usage", lambda *_: {})
    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    client = TestClient(app, base_url="http://localhost:8000")
    got = client.get("/v1/ultron/apps", headers={"Origin": origin})
    assert got.status_code == status
