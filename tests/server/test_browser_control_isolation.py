"""Regression tests for Issue #30: desktop_control decoupling and opt-outs."""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")


def test_browser_control_has_no_desktop_control_dependency() -> None:
    """browser_control must never import or call desktop_control."""
    path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "ultron"
        / "server"
        / "browser_control.py"
    )
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all("desktop_control" not in alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert "desktop_control" not in (node.module or "")
            assert all("desktop_control" not in alias.name for alias in node.names)
    assert "desktop_control" not in source


def test_browser_devtools_uses_playwright_without_desktop_control(
    monkeypatch,
) -> None:
    """browser_devtools opens DevTools via Playwright instead of OS F12."""
    from ultron.server import browser_control

    monkeypatch.setattr(browser_control, "_last_f12", 0.0)
    monkeypatch.setitem(sys.modules, "ultron.server.desktop_control", None)

    fake_page = MagicMock()
    fake_page.url = "https://example.com"
    fake_worker = SimpleNamespace(
        _ctx=object(),
        _page=MagicMock(return_value=fake_page),
    )

    class _FakeHandle:
        def call(self, fn, timeout=60):
            return fn(fake_worker)

    monkeypatch.setattr(browser_control, "_w", lambda: _FakeHandle())

    result = browser_control.run("browser_devtools", {}, "open devtools")
    assert "Developer tools are open" in result
    fake_worker._page.assert_any_call()
    fake_worker._page.assert_any_call(devtools=True)
    fake_page.goto.assert_called_once_with(
        "https://example.com", wait_until="domcontentloaded", timeout=30000
    )


def test_browser_key_f12_routes_without_desktop_control(monkeypatch) -> None:
    """browser_key(f12) delegates to Playwright browser_devtools without OS input."""
    from ultron.server import browser_control

    monkeypatch.setattr(browser_control, "_last_f12", 0.0)
    monkeypatch.setitem(sys.modules, "ultron.server.desktop_control", None)

    fake_page = MagicMock()
    fake_page.url = "about:blank"
    fake_worker = SimpleNamespace(
        _ctx=None,
        _page=MagicMock(return_value=fake_page),
    )

    class _FakeHandle:
        def call(self, fn, timeout=60):
            return fn(fake_worker)

    monkeypatch.setattr(browser_control, "_w", lambda: _FakeHandle())

    result = browser_control.run("browser_key", {"key": "f12"}, "press f12")
    assert "Developer tools are open" in result
    fake_worker._page.assert_called_once_with(devtools=True)


def test_ultron_brain_can_disable_desktop_control_and_bugbounty(monkeypatch) -> None:
    """Env flags de-wire desktop_control and bugbounty."""
    from ultron.server import ultron_brain

    monkeypatch.setenv("ULTRON_DISABLE_DESKTOP_CONTROL", "1")
    monkeypatch.setenv("ULTRON_DISABLE_BUGBOUNTY", "1")
    monkeypatch.setitem(sys.modules, "ultron.server.desktop_control", None)
    monkeypatch.setitem(sys.modules, "ultron.server.bugbounty", None)

    modules = ultron_brain._modules()
    module_names = {m.__name__ for m in modules}
    assert "ultron.server.desktop_control" not in module_names
    assert "ultron.server.bugbounty" not in module_names

    tool_names = {t["function"]["name"] for t in ultron_brain._tools()}
    assert "desktop_click" not in tool_names
    assert "desktop_elements" not in tool_names
    assert "bugbounty_scope" not in tool_names
    assert "bugbounty_recon" not in tool_names

    guard = ultron_brain._guard_prompt()
    assert "desktop_click" not in guard
    assert "bugbounty_scope" not in guard

    # Even if a pending approval draft targeted desktop_control, _approved refuses it.
    denied = ultron_brain._approved(
        "conv-1",
        {
            "kind": "pc",
            "mod": "ultron.server.desktop_control",
            "action": "desktop_click",
            "args": {"name": "OK"},
            "say": "Click OK?",
        },
        "yes",
    )
    assert denied == "That action is disabled."


def test_ultron_bugbounty_route_respects_disable_flag(monkeypatch) -> None:
    """GET /v1/ultron/bugbounty returns disabled state when opted out."""
    from ultron.server import ultron_brain

    monkeypatch.setenv("ULTRON_DISABLE_BUGBOUNTY", "1")
    monkeypatch.setitem(sys.modules, "ultron.server.bugbounty", None)
    fake_request = SimpleNamespace(
        headers={"host": "127.0.0.1:8000", "origin": "http://localhost:5173"}
    )
    payload = ultron_brain.ultron_bugbounty(fake_request)
    assert payload == {"active": None, "disabled": True}


def test_ultron_brain_default_wiring_includes_optional_modules(monkeypatch) -> None:
    """Default configuration retains desktop_control and bugbounty."""
    from ultron.server import ultron_brain

    monkeypatch.delenv("ULTRON_DISABLE_DESKTOP_CONTROL", raising=False)
    monkeypatch.delenv("ULTRON_DISABLE_BUGBOUNTY", raising=False)

    fake_desktop = SimpleNamespace(
        __name__="ultron.server.desktop_control",
        TOOLS=[{"type": "function", "function": {"name": "desktop_click"}}],
        NAMES={"desktop_click"},
    )
    monkeypatch.setitem(sys.modules, "ultron.server.desktop_control", fake_desktop)

    module_names = {m.__name__ for m in ultron_brain._modules()}
    assert "ultron.server.desktop_control" in module_names
    assert "ultron.server.bugbounty" in module_names
    assert "desktop_click" in ultron_brain._guard_prompt()
    assert "bugbounty_scope" in ultron_brain._guard_prompt()
