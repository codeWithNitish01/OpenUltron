from pathlib import Path
from fastapi.testclient import TestClient
import pytest

def test_debug(client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from ultron import owner_lock
    monkeypatch.setattr(owner_lock, "KEY", tmp_path / "owner.key")
    key = owner_lock.enable()
    print("locked:", owner_lock.locked(), "KEY:", owner_lock.KEY)
    r = client.post("/v1/ultron/settings", json={"provider": "openrouter"})
    print("status:", r.status_code, "owner_ok after:", owner_lock.owner_ok.get())
    assert False
