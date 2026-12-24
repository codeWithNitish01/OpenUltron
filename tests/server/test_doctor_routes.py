"""Tests for ``ultron.server.doctor_routes`` (HUD Doctor / Diagnostics panel)."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.cli.doctor_cmd import CheckResult


def _make_app(monkeypatch):
    from ultron.server import doctor_routes

    app = FastAPI()
    app.include_router(doctor_routes.doctor_router)
    return app, doctor_routes


class TestDoctorGet:
    def test_get_returns_checks(self, monkeypatch, tmp_path):
        """Monkeypatched checks come back with a summary."""

        def fake_checks(*, probe_remote=False):
            return [
                CheckResult("Python version", "ok", "3.11.0"),
                CheckResult("Config file", "warn", "Not found at /x/config.toml"),
                CheckResult("Microphone", "fail", "No input device found"),
            ]

        monkeypatch.setattr(
            "ultron.server.doctor_routes._run_all_checks", fake_checks
        )
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.get("/v1/ultron/doctor")
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["summary"] == {"ok": 1, "warn": 1, "fail": 1}
        assert [c["name"] for c in data["checks"]] == [
            "Python version",
            "Config file",
            "Microphone",
        ]
        assert data["checks"][0]["status"] == "ok"

    def test_get_never_raises(self, monkeypatch):
        """A crashing check set still returns ok=False with empty checks."""

        def boom(*, probe_remote=False):
            raise RuntimeError("boom")

        monkeypatch.setattr(
            "ultron.server.doctor_routes._run_all_checks", boom
        )
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.get("/v1/ultron/doctor")
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is False
        assert "boom" in data["error"]
        assert data["checks"] == []


class TestDoctorTry:
    def test_try_success(self, monkeypatch):
        """A happy-path Ollama answer comes back with ok=True and ms."""

        class Resp:
            status_code = 200

            def json(self):
                return {"message": {"content": "OK"}}

        def post(url, json=None, timeout=None):
            assert json["model"] == "qwen3.5:2b"
            assert json["stream"] is False
            return Resp()

        monkeypatch.setattr("ultron.server.doctor_routes.httpx.post", post)
        monkeypatch.setattr(
            "ultron.server.doctor_routes.ollama_models", lambda u=None: ["qwen3.5:2b"]
        )
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.post(
            "/v1/ultron/doctor/try",
            json={"model": "qwen3.5:2b"},
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["model"] == "qwen3.5:2b"
        assert data["answer"] == "OK"
        assert isinstance(data["ms"], int) and data["ms"] >= 0
        assert data["installed"] == ["qwen3.5:2b"]

    def test_try_failure(self, monkeypatch):
        """A failing Ollama call returns ok=False with an error (HTTP 200)."""

        def post(url, json=None, timeout=None):
            raise httpx.ConnectError("refused")

        monkeypatch.setattr("ultron.server.doctor_routes.httpx.post", post)
        monkeypatch.setattr(
            "ultron.server.doctor_routes.ollama_models", lambda u=None: []
        )
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.post(
            "/v1/ultron/doctor/try",
            json={},
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is False
        assert "ConnectError" in data["error"]
        assert isinstance(data["ms"], int)
        assert data["installed"] == []

    def test_try_defaults_to_config_model(self, monkeypatch):
        """No body falls back to OMNIROUTE_LOCAL_FALLBACK from cloud-keys.env."""

        class Resp:
            status_code = 200

            def json(self):
                return {"message": {"content": "OK"}}

        sent = {}

        def post(url, json=None, timeout=None):
            sent["model"] = json["model"]
            return Resp()

        monkeypatch.setattr("ultron.server.doctor_routes.httpx.post", post)
        monkeypatch.setattr(
            "ultron.server.doctor_routes.ollama_models", lambda u=None: []
        )
        monkeypatch.setattr(
            "ultron.server.doctor_routes.read_keys",
            lambda path=None: {"OMNIROUTE_LOCAL_FALLBACK": "llama3:8b"},
        )
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.post(
            "/v1/ultron/doctor/try",
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 200
        assert sent["model"] == "llama3:8b"


class TestDoctorSwitchLocal:
    def test_switch_writes_keys_and_env(self, monkeypatch, tmp_path):
        """Switching a known model preserves other keys and sets env + brain attr."""
        keys_file = tmp_path / "cloud-keys.env"

        def fake_read_keys(path=None):
            return {"OLLAMA_HOST": "http://localhost:11434", "OTHER_KEY": "keep"}

        def fake_write_keys(values, path=None):
            Path(path or keys_file).write_text(
                "\n".join(f"{k}={v}" for k, v in values.items())
            )

        import types

        import ultron.server.doctor_routes as dr

        monkeypatch.setattr(dr, "read_keys", fake_read_keys)
        monkeypatch.setattr(dr, "write_keys", fake_write_keys)
        monkeypatch.setattr(
            dr, "ollama_models", lambda u=None: ["llama3:8b", "qwen3.5:2b"]
        )
        monkeypatch.setattr(dr.os, "environ", {"OMNIROUTE_LOCAL_FALLBACK": "old"})
        fake_brain = types.SimpleNamespace(LOCAL_MODEL="old")
        monkeypatch.setattr(dr, "ultron_brain", fake_brain)

        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.post(
            "/v1/ultron/doctor/switch-local",
            json={"model": "llama3:8b"},
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 200
        assert r.json() == {"ok": True, "model": "llama3:8b"}
        assert dr.os.environ["OMNIROUTE_LOCAL_FALLBACK"] == "llama3:8b"
        assert fake_brain.LOCAL_MODEL == "llama3:8b"
        text = Path(keys_file).read_text()
        assert "OTHER_KEY=keep" in text
        assert "OMNIROUTE_LOCAL_FALLBACK=llama3:8b" in text

    def test_switch_rejects_empty_model(self, monkeypatch):
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.post(
            "/v1/ultron/doctor/switch-local",
            json={"model": ""},
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 400
        r = client.post(
            "/v1/ultron/doctor/switch-local",
            json={},
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 400

    def test_switch_rejects_unknown_model(self, monkeypatch):
        import ultron.server.doctor_routes as dr

        monkeypatch.setattr(dr, "ollama_models", lambda u=None: ["llama3:8b"])
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.post(
            "/v1/ultron/doctor/switch-local",
            json={"model": "nope:99"},
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 400
        assert "nope" in r.json()["detail"]


class TestDoctorTryDoesNotBlock:
    """The local-model probe holds for up to 30s. It must not hold the loop."""

    def test_slow_probe_does_not_freeze_other_requests(self, monkeypatch):
        import asyncio
        import time

        import ultron.server.doctor_routes as dr

        def slow_post(*args, **kwargs):
            time.sleep(2.0)  # stand-in for a slow local model
            return httpx.Response(
                200,
                json={"message": {"content": "OK"}},
                request=httpx.Request("POST", "http://127.0.0.1/"),
            )

        monkeypatch.setattr(dr.httpx, "post", slow_post)
        monkeypatch.setattr(dr, "read_keys", lambda: {})
        monkeypatch.setattr(dr, "ollama_models", lambda u=None: ["llama3:8b"])
        app, _ = _make_app(monkeypatch)

        async def scenario():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1:8010"
            ) as client:
                t_start = time.monotonic()
                probe = asyncio.create_task(
                    client.post(
                        "/v1/ultron/doctor/try",
                        json={},
                        headers={"Content-Type": "application/json"},
                    )
                )
                await asyncio.sleep(0.1)  # let the probe enter the blocking call
                other = await client.get("/v1/ultron/doctor")
                # Measured from BEFORE the probe started: inline, this call cannot
                # return until the 2s probe is over.
                waited = time.monotonic() - t_start
                probed = await probe
                return other, probed, waited

        other, probed, waited = asyncio.run(scenario())
        assert other.status_code in (200, 500)
        assert probed.status_code == 200
        assert probed.json()["answer"] == "OK"
        # Inline, this waited the full 2s (the maintainer measured 5.6s for 5s).
        assert waited < 1.0, f"another request waited {waited:.2f}s behind the probe"


class TestSwitchLocalIsPcOnly:
    def test_rejects_a_non_local_caller(self, monkeypatch):
        import ultron.server.doctor_routes as dr

        def not_local(request):
            raise dr.HTTPException(status_code=403, detail="Only from this PC")

        monkeypatch.setattr(dr, "_local_only", not_local)
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.post(
            "/v1/ultron/doctor/switch-local",
            json={"model": "llama3:8b"},
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 403

    def test_writes_nothing_when_non_local(self, monkeypatch):
        import ultron.server.doctor_routes as dr

        wrote = []
        monkeypatch.setattr(dr, "read_keys", lambda: {})
        monkeypatch.setattr(dr, "write_keys", lambda k: wrote.append(k))
        monkeypatch.setattr(dr, "ollama_models", lambda u=None: ["llama3:8b"])

        def not_local(request):
            raise dr.HTTPException(status_code=403, detail="Only from this PC")

        monkeypatch.setattr(dr, "_local_only", not_local)
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.post(
            "/v1/ultron/doctor/switch-local",
            json={"model": "llama3:8b"},
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 403
        assert wrote == []


class TestDoctorGetListsLocalModels:
    def test_get_returns_local_models_so_the_switcher_can_show(self, monkeypatch):
        """Point 3: the picker must not wait for a failed probe to know the list."""
        import ultron.server.doctor_routes as dr

        monkeypatch.setattr(
            "ultron.server.doctor_routes._run_all_checks",
            lambda *, probe_remote=False: [CheckResult("Python", "ok", "3.12")],
        )
        monkeypatch.setattr(
            dr, "ollama_models", lambda u=None: ["llama3:8b", "qwen3:4b"]
        )
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        data = client.get("/v1/ultron/doctor").json()
        assert data["local_models"] == ["llama3:8b", "qwen3:4b"]

    def test_get_still_answers_when_ollama_is_down(self, monkeypatch):
        import ultron.server.doctor_routes as dr

        monkeypatch.setattr(
            "ultron.server.doctor_routes._run_all_checks",
            lambda *, probe_remote=False: [CheckResult("Python", "ok", "3.12")],
        )

        def boom(u=None):
            raise RuntimeError("connection refused")

        monkeypatch.setattr(dr, "ollama_models", boom)
        app, _ = _make_app(monkeypatch)
        client = TestClient(app, base_url="http://127.0.0.1:8010")
        r = client.get("/v1/ultron/doctor")
        assert r.status_code == 200
        assert r.json()["local_models"] == []
