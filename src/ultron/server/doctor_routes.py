"""``/v1/ultron/doctor`` endpoints for the HUD Doctor / Diagnostics panel.

Reuses the existing CLI doctor checks and the first-run Ollama helpers, so the
panel never duplicates a check or a connection path.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List

import httpx
from fastapi import APIRouter, HTTPException, Request

from ultron.cli.doctor_cmd import CheckResult, _run_all_checks
from ultron.first_run import (
    DEFAULT_LOCAL_MODEL,
    ollama_models,
    ollama_url,
    read_keys,
    write_keys,
)
from ultron.server import ultron_brain
from ultron.server.ultron_brain import _check

doctor_router = APIRouter()


def _checks_to_dicts(checks: List[CheckResult]) -> List[Dict[str, Any]]:
    """Convert CheckResult dataclasses into JSON-serializable dicts."""
    return [
        {
            "name": c.name,
            "status": c.status,
            "message": c.message,
            "details": c.details,
            # `fix` was added to CheckResult later; older builds don't have it.
            "fix": getattr(c, "fix", None),
        }
        for c in checks
    ]


@doctor_router.get("/v1/ultron/doctor")
def doctor(request: Request) -> Dict[str, Any]:
    """Run all diagnostic checks and return them as JSON."""
    _check(request)
    try:
        checks = _run_all_checks(probe_remote=False)
    except Exception as exc:  # never raise: report the failure instead
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "checks": [],
        }
    ok = sum(1 for c in checks if c.status == "ok")
    warn = sum(1 for c in checks if c.status == "warn")
    fail = sum(1 for c in checks if c.status == "fail")
    return {
        "ok": True,
        "summary": {"ok": ok, "warn": warn, "fail": fail},
        "checks": _checks_to_dicts(checks),
    }


@doctor_router.post("/v1/ultron/doctor/try")
async def doctor_try(request: Request) -> Dict[str, Any]:
    """Send a tiny prompt to the local Ollama model and report the answer."""
    _check(request, json_body=True)

    start = time.monotonic()
    model: str | None = None
    try:
        body: Dict[str, Any] = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        requested = body.get("model")
        model = requested if isinstance(requested, str) and requested.strip() else None

        keys = read_keys()
        model = (
            model.strip()
            if model
            else keys.get("OMNIROUTE_LOCAL_FALLBACK", "").strip()
            or DEFAULT_LOCAL_MODEL
        )
        url = ollama_url()

        try:
            installed = ollama_models(url) or []
        except Exception:
            installed = []

        # Fall back to the first installed model when nothing is configured.
        if not model and installed:
            model = installed[0]

        prompt = "Say OK in one word."
        r = httpx.post(
            f"{url}/api/chat",
            json={
                "model": model or DEFAULT_LOCAL_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "think": False,
                "options": {"num_ctx": 2048, "num_predict": 40},
            },
            timeout=httpx.Timeout(30.0, connect=5.0),
        )
        ms = int((time.monotonic() - start) * 1000)

        if r.status_code >= 400:
            return {
                "ok": False,
                "model": model or DEFAULT_LOCAL_MODEL,
                "error": f"HTTP {r.status_code}: {r.text[:200]}",
                "ms": ms,
                "installed": installed,
            }

        answer = ""
        try:
            answer = (r.json().get("message") or {}).get("content", "") or ""
        except Exception:
            answer = r.text[:200]

        return {
            "ok": True,
            "model": model or DEFAULT_LOCAL_MODEL,
            "answer": answer,
            "ms": ms,
            "installed": installed,
        }
    except Exception as exc:  # never raise: report the failure instead
        ms = int((time.monotonic() - start) * 1000)
        return {
            "ok": False,
            "model": model or DEFAULT_LOCAL_MODEL,
            "error": f"{type(exc).__name__}: {exc}",
            "ms": ms,
            "installed": [],
        }


@doctor_router.post("/v1/ultron/doctor/switch-local")
async def doctor_switch_local(request: Request) -> Dict[str, Any]:
    """Persist a new local fallback model in cloud-keys.env."""
    _check(request, json_body=True)

    try:
        body: Dict[str, Any] = {}
        try:
            body = await request.json()
        except Exception:
            body = {}
        model = body.get("model")
        if not isinstance(model, str) or not model.strip():
            raise HTTPException(status_code=400, detail="model is required")
        model = model.strip()

        url = ollama_url()
        try:
            installed = ollama_models(url) or []
        except Exception:
            installed = []
        if model not in installed:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"unknown model {model!r} (installed: "
                    f"{', '.join(installed) or 'none'})"
                ),
            )

        keys = read_keys()
        keys["OMNIROUTE_LOCAL_FALLBACK"] = model
        write_keys(keys)
        os.environ["OMNIROUTE_LOCAL_FALLBACK"] = model

        if hasattr(ultron_brain, "LOCAL_MODEL"):
            ultron_brain.LOCAL_MODEL = model

        return {"ok": True, "model": model}
    except HTTPException:
        raise
    except Exception as exc:  # never raise: report the failure instead
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}")


__all__ = ["doctor_router"]
