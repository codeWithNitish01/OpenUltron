"""Browser backend failover for browser tasks.

A browser task runs against an ordered list of backends.  Each backend is
started lazily, only when the task actually needs a page, and a failed step
(navigation error, missing selector, page crash, timeout) reopens the last URL
in the next backend and retries the step.  Every successful step is recorded
with the backend that served it.

Honest limit: cookies and logins do not transfer between backends.  Failover
is therefore only useful for public, anonymous pages.  When a backend lands on
a login wall the browser stops with :class:`LoginWallDetected` instead of
retrying the same wall forever on every backend.

Default order: Chromium over CDP -> BrowserOS neo (MCP, port 9010) -> Obscura
(optional headless binary).  Configure it with ``ULTRON_BROWSER_BACKENDS`` (a
comma-separated list of backend names) or by passing ``backends`` /
``order`` directly.
"""

from __future__ import annotations

import os
import shlex
import socket
import subprocess
import time
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence
from urllib.parse import urlsplit

__all__ = [
    "BackendUnavailable",
    "BrowserBackend",
    "BrowserBackendError",
    "BrowserOSNeoBackend",
    "BrowserStepFailed",
    "FailoverBrowser",
    "FailoverPage",
    "LoginWallDetected",
    "ObscuraBackend",
    "PlaywrightCDPBackend",
    "ServedStep",
    "default_backends",
    "detect_login_wall",
]


class BrowserBackendError(RuntimeError):
    """Base error for browser backend and failover failures."""


class BackendUnavailable(BrowserBackendError):
    """A backend cannot be started (missing dependency, binary or service)."""


class BrowserStepFailed(BrowserBackendError):
    """Every backend failed the step or the reopened page."""


class LoginWallDetected(BrowserStepFailed):
    """The page needs a login; failover cannot carry cookies between backends."""


@dataclass(frozen=True)
class ServedStep:
    """One successful browser step and the backend that served it."""

    step: str
    backend: str
    attempt: int


# ---------------------------------------------------------------------------
# Backend interface
# ---------------------------------------------------------------------------


class BrowserBackend(ABC):
    """A lazily started browser backend.

    ``start()`` returns a page-like object (Playwright page, MCP page shim,
    ...) and is called at most once until ``stop()``.  ``health_check()`` must
    be cheap and side-effect free: it decides whether the backend is even
    worth trying, without starting anything.
    """

    name = "backend"

    def __init__(self) -> None:
        self._handle: Any | None = None

    @property
    def started(self) -> bool:
        return self._handle is not None

    def health_check(self) -> bool:
        """Return True when the backend looks usable.  Never starts it."""
        return True

    def start(self) -> Any:
        try:
            handle = self._open()
        except Exception:
            self._abort_open()
            raise
        self._handle = handle
        return handle

    def stop(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            self._close(handle)

    @abstractmethod
    def _open(self) -> Any:
        """Create and return the page-like handle.  Raise if unavailable."""

    def _abort_open(self) -> None:
        """Clean up a partially started backend after ``_open`` raised."""

    def _close(self, handle: Any) -> None:
        close = getattr(handle, "close", None)
        if callable(close):
            close()


# ---------------------------------------------------------------------------
# Failover driver
# ---------------------------------------------------------------------------


_ACTION_METHODS = frozenset(
    {
        "check",
        "click",
        "eval_on_selector_all",
        "evaluate",
        "fill",
        "hover",
        "inner_text",
        "press",
        "query_selector",
        "screenshot",
        "select_option",
        "text_content",
        "title",
        "type",
        "wait_for_selector",
    }
)

_LOGIN_PATH_HINTS = (
    "/login",
    "/signin",
    "/sign-in",
    "/sign_in",
    "/auth/",
    "/session/new",
)
_LOGIN_TEXT_HINTS = (
    "sign in to continue",
    "log in to continue",
    "please sign in",
    "please log in",
    "you must be logged in",
    "you must sign in",
    "create an account to continue",
)


def detect_login_wall(page: Any, url: str | None = None) -> str | None:
    """Return a human reason when *page* looks like a login wall, else None.

    Deliberately conservative: a password field alone (checkout, settings)
    is not a login wall unless the URL, title or page text also says so.
    """
    try:
        current_url = url or getattr(page, "url", "") or ""
    except Exception:
        current_url = url or ""
    path = urlsplit(current_url).path.lower()
    for hint in _LOGIN_PATH_HINTS:
        if hint in path:
            return f"URL path {path!r} is a login page"

    try:
        title = (page.title() or "").lower()
    except Exception:
        title = ""
    try:
        text = (page.inner_text("body") or "")[:2000].lower()
    except Exception:
        text = ""

    for hint in _LOGIN_TEXT_HINTS:
        if hint in text:
            return f"page says {hint!r}"
    if title and any(word in title for word in ("sign in", "log in", "login")):
        return f"page title {title!r} is a sign-in page"

    try:
        has_password = page.locator("input[type=password]").count() > 0
    except Exception:
        has_password = False
    if has_password and (
        "login" in path or "sign in" in text or "log in" in text or "password" in title
    ):
        return "password field on a sign-in page"
    return None


class FailoverBrowser:
    """Drive an ordered list of lazily started browser backends."""

    def __init__(self, backends: Sequence[BrowserBackend] | None = None) -> None:
        self._backends = list(backends) if backends is not None else default_backends()
        if not self._backends:
            raise ValueError("At least one browser backend is required.")
        self._index = 0
        self._page: Any | None = None
        self._last_url: str | None = None
        self.served_steps: list[ServedStep] = []

    def __enter__(self) -> FailoverBrowser:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def page(self) -> FailoverPage:
        """The failover page, starting backends only when first used."""
        self._ensure_page()
        return FailoverPage(self)

    @property
    def current_backend(self) -> str | None:
        if self._page is None:
            return None
        return self._backends[self._index].name

    def _ensure_page(self) -> Any:
        if self._page is not None:
            return self._page
        while self._index < len(self._backends):
            backend = self._backends[self._index]
            try:
                healthy = backend.health_check()
            except Exception:
                healthy = False
            if not healthy:
                self._index += 1
                continue
            try:
                self._page = backend.start()
            except Exception:
                backend.stop()
                self._index += 1
                continue
            return self._page
        names = ", ".join(backend.name for backend in self._backends)
        raise BackendUnavailable(
            f"No browser backend available (tried: {names}). Install one with "
            "'uv sync --extra browser' for Chromium, start BrowserOS neo on "
            "port 9010, or point ULTRON_OBSCURA_BIN at an Obscura binary."
        )

    def _discard_current(self) -> None:
        if self._index < len(self._backends):
            self._backends[self._index].stop()
        self._page = None
        self._index += 1

    def _ensure_page_at_url(self) -> Any:
        """Start the next backend and reopen the last URL there."""
        while True:
            page = self._ensure_page()
            if not self._last_url:
                return page
            try:
                page.goto(self._last_url)
                return page
            except Exception as exc:
                self._discard_current()
                if self._index >= len(self._backends):
                    raise BrowserStepFailed(
                        f"Could not reopen {self._last_url} in any backend: {exc}"
                    ) from exc

    def _record(self, step: str, attempt: int) -> None:
        self.served_steps.append(
            ServedStep(
                step=step, backend=self.current_backend or "unknown", attempt=attempt
            )
        )

    def close(self) -> None:
        for backend in self._backends:
            backend.stop()
        self._page = None


class FailoverPage:
    """Page proxy that retries a failed step on the next backend."""

    def __init__(self, browser: FailoverBrowser) -> None:
        self._browser = browser

    def goto(self, url: str, wait_until: str = "load", **kwargs: Any) -> Any:
        self._browser._last_url = url
        result = self._run(
            "goto",
            lambda page: page.goto(url, wait_until=wait_until, **kwargs),
            reopen=False,
        )
        self._guard_login_wall(url)
        return result

    def _run(
        self, step: str, action: Callable[[Any], Any], *, reopen: bool = True
    ) -> Any:
        attempt = 0
        while True:
            attempt += 1
            page = self._browser._ensure_page()
            try:
                result = action(page)
            except LoginWallDetected:
                raise
            except Exception as exc:
                self._browser._discard_current()
                if self._browser._index >= len(self._browser._backends):
                    raise BrowserStepFailed(
                        f"All browser backends failed at step {step!r}: {exc}"
                    ) from exc
                if reopen:
                    self._browser._ensure_page_at_url()
                    if self._browser._last_url:
                        self._guard_login_wall(self._browser._last_url)
                continue
            self._browser._record(step, attempt)
            return result

    def _guard_login_wall(self, url: str) -> None:
        page = self._browser._ensure_page()
        reason = detect_login_wall(page, url)
        if reason:
            raise LoginWallDetected(
                f"Login wall detected at {url} ({reason}). Browser failover only "
                "works for public, anonymous pages: cookies and logins do not "
                "transfer between backends, so retrying elsewhere cannot help. "
                "Sign in with one backend, or use the page's public/API route."
            )

    def __getattr__(self, name: str) -> Any:
        page = self._browser._ensure_page()
        attr = getattr(page, name)
        if callable(attr) and name in _ACTION_METHODS:

            def run(*args: Any, **kwargs: Any) -> Any:
                return self._run(
                    name, lambda current: getattr(current, name)(*args, **kwargs)
                )

            return run
        return attr


# ---------------------------------------------------------------------------
# Real backends
# ---------------------------------------------------------------------------


def _has_playwright() -> bool:
    try:
        import playwright  # noqa: F401
    except Exception:
        return False
    return True


class PlaywrightCDPBackend(BrowserBackend):
    """Chromium driven by Playwright.

    Connects to an existing CDP endpoint when ``cdp_url`` (or
    ``ULTRON_BROWSER_CDP_URL``) is set, otherwise launches a local headless
    Chromium.  Playwright speaks CDP to Chromium in both cases.
    """

    name = "chromium"

    def __init__(self, cdp_url: str | None = None, *, headless: bool = True) -> None:
        super().__init__()
        self._cdp_url = cdp_url or os.environ.get("ULTRON_BROWSER_CDP_URL") or None
        self._headless = headless
        self._playwright: Any | None = None
        self._browser: Any | None = None

    def health_check(self) -> bool:
        return _has_playwright()

    def _open(self) -> Any:
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        if self._cdp_url:
            self._browser = self._playwright.chromium.connect_over_cdp(self._cdp_url)
            contexts = self._browser.contexts
            context = contexts[0] if contexts else self._browser.new_context()
            pages = context.pages
            return pages[0] if pages else context.new_page()
        self._browser = self._playwright.chromium.launch(headless=self._headless)
        return self._browser.new_page()

    def _close(self, handle: Any) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        finally:
            if self._playwright is not None:
                self._playwright.stop()
            self._browser = self._playwright = None

    def _abort_open(self) -> None:
        self._close(None)


def _mcp_text(result: dict[str, Any]) -> str:
    parts = []
    for item in result.get("content", []) or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text", "")))
    return "\n".join(parts)


class _MCPPage:
    """Minimal page-like shim over BrowserOS neo's MCP browser tools."""

    def __init__(self, client: Any, tool_names: Iterable[str]) -> None:
        self._client = client
        self._tool_names = set(tool_names)
        self.url = ""

    def _tool(self, candidates: Sequence[str]) -> str:
        for candidate in candidates:
            if candidate in self._tool_names:
                return candidate
        for tool in sorted(self._tool_names):
            if any(tool.endswith(candidate) for candidate in candidates):
                return tool
        raise BackendUnavailable(
            f"BrowserOS neo exposes no {candidates[0]!r} tool "
            f"(available: {', '.join(sorted(self._tool_names)) or 'none'})."
        )

    def _call(
        self, candidates: Sequence[str], arguments: dict[str, Any]
    ) -> dict[str, Any]:
        result = self._client.call_tool(self._tool(candidates), arguments)
        if result.get("isError"):
            raise BrowserStepFailed(_mcp_text(result) or "MCP browser tool failed")
        return result

    def goto(self, url: str, wait_until: str = "load") -> dict[str, Any]:
        self.url = url
        return self._call(("browser_navigate", "navigate", "open_url"), {"url": url})

    def click(self, selector: str) -> dict[str, Any]:
        return self._call(("browser_click", "click"), {"selector": selector})

    def fill(self, selector: str, text: str) -> dict[str, Any]:
        return self._call(
            ("browser_type", "type", "fill"), {"selector": selector, "text": text}
        )

    def type(self, selector: str, text: str) -> dict[str, Any]:
        return self.fill(selector, text)

    def inner_text(self, selector: str = "body") -> str:
        result = self._call(
            ("browser_extract", "extract_text", "get_text", "inner_text"),
            {"selector": selector},
        )
        return _mcp_text(result)

    def title(self) -> str:
        result = self._call(("browser_title", "get_title", "title"), {})
        return _mcp_text(result)

    def locator(self, selector: str) -> Any:
        raise BackendUnavailable(
            "The BrowserOS neo MCP backend does not implement locator(); "
            "login-wall detection falls back to URL and page text."
        )


class BrowserOSNeoBackend(BrowserBackend):
    """BrowserOS neo over MCP (default ``http://127.0.0.1:9010/mcp``)."""

    name = "browseros-neo"

    def __init__(self, url: str | None = None) -> None:
        super().__init__()
        self._url = (
            url
            or os.environ.get("ULTRON_BROWSEROS_NEO_URL")
            or "http://127.0.0.1:9010/mcp"
        )
        self._client: Any | None = None

    def health_check(self) -> bool:
        try:
            parts = urlsplit(self._url)
            host = parts.hostname
            if not host:
                return False
            port = parts.port or (443 if parts.scheme == "https" else 80)
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except Exception:
            return False

    def _open(self) -> Any:
        from ultron.mcp.client import MCPClient
        from ultron.mcp.transport import StreamableHTTPTransport

        self._client = MCPClient(StreamableHTTPTransport(self._url))
        self._client.initialize()
        tools = self._client.list_tools()
        return _MCPPage(self._client, [tool.name for tool in tools])

    def _close(self, handle: Any) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None


class ObscuraBackend(BrowserBackend):
    """Optional Obscura headless browser, driven over CDP.

    The binary defaults to ``~/bin/obscura.exe`` and can be set with
    ``ULTRON_OBSCURA_BIN``.  Obscura is assumed to accept a Chromium-style
    ``--remote-debugging-port``; override the arguments with
    ``ULTRON_OBSCURA_ARGS`` if the local build differs.  Missing binary or
    missing Playwright makes the backend unavailable, never fatal.
    """

    name = "obscura"

    def __init__(
        self,
        binary: str | None = None,
        *,
        port: int | None = None,
        args: str | None = None,
    ) -> None:
        super().__init__()
        default_binary = os.environ.get("ULTRON_OBSCURA_BIN") or "~/bin/obscura.exe"
        self._binary = os.path.expanduser(binary or default_binary)
        self._port = int(port or os.environ.get("ULTRON_OBSCURA_PORT") or 9222)
        self._args = args if args is not None else os.environ.get("ULTRON_OBSCURA_ARGS")
        self._process: subprocess.Popen[Any] | None = None
        self._playwright: Any | None = None
        self._browser: Any | None = None

    def health_check(self) -> bool:
        return (
            os.path.isfile(self._binary)
            and os.access(self._binary, os.X_OK)
            and _has_playwright()
        )

    def _open(self) -> Any:
        if not os.path.isfile(self._binary):
            raise BackendUnavailable(f"Obscura binary not found at {self._binary}")

        args = (
            shlex.split(self._args)
            if self._args
            else ["--remote-debugging-port", str(self._port)]
        )
        self._process = subprocess.Popen(
            [self._binary, *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        endpoint = f"http://127.0.0.1:{self._port}/json/version"
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise BackendUnavailable("Obscura exited during startup")
            try:
                with urllib.request.urlopen(endpoint, timeout=0.5):
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise BackendUnavailable(f"Obscura did not expose CDP on port {self._port}")

        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.connect_over_cdp(
            f"http://127.0.0.1:{self._port}"
        )
        contexts = self._browser.contexts
        context = contexts[0] if contexts else self._browser.new_context()
        pages = context.pages
        return pages[0] if pages else context.new_page()

    def _close(self, handle: Any) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
            if self._playwright is not None:
                self._playwright.stop()
        finally:
            self._browser = self._playwright = None
            if self._process is not None:
                if self._process.poll() is None:
                    self._process.terminate()
                    try:
                        self._process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self._process.kill()
                self._process = None

    def _abort_open(self) -> None:
        self._close(None)


_BACKEND_FACTORIES: dict[str, Callable[[], BrowserBackend]] = {
    "chromium": PlaywrightCDPBackend,
    "browseros-neo": BrowserOSNeoBackend,
    "obscura": ObscuraBackend,
}

_DEFAULT_ORDER = ("chromium", "browseros-neo", "obscura")


def default_backends(order: Sequence[str] | str | None = None) -> list[BrowserBackend]:
    """Build the configured, ordered backend list.

    ``order`` wins over ``ULTRON_BROWSER_BACKENDS``; both accept names from
    ``chromium``, ``browseros-neo`` and ``obscura``.
    """
    if order is None:
        env = os.environ.get("ULTRON_BROWSER_BACKENDS")
        order = env.split(",") if env else _DEFAULT_ORDER
    if isinstance(order, str):
        order = order.split(",")
    names = [name.strip() for name in order if name and name.strip()]
    if not names:
        raise ValueError("ULTRON_BROWSER_BACKENDS selects no browser backend.")

    backends: list[BrowserBackend] = []
    for name in names:
        factory = _BACKEND_FACTORIES.get(name)
        if factory is None:
            raise ValueError(
                f"Unknown browser backend {name!r}; choose from "
                f"{', '.join(sorted(_BACKEND_FACTORIES))}."
            )
        backends.append(factory())
    return backends
