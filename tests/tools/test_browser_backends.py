"""Tests for browser backend failover."""

from __future__ import annotations

import pytest

from ultron.tools.browser_backends import (
    BackendUnavailable,
    BrowserBackend,
    BrowserStepFailed,
    FailoverBrowser,
    LoginWallDetected,
    default_backends,
    detect_login_wall,
)


class FakeLocator:
    def __init__(self, count: int) -> None:
        self._count = count

    def count(self) -> int:
        return self._count


class FakePage:
    """Page-like fake that fails on demand through its backend's behaviour map."""

    def __init__(self, backend: FakeBackend) -> None:
        self.backend = backend
        self.url = ""
        self.text = ""
        self.title_text = ""
        self.actions: list[tuple[str, str]] = []

    def _behave(self, action: str, *args) -> None:
        self.actions.append((action, args[0] if args else ""))
        behaviour = self.backend.behaviour.get(action)
        if behaviour is not None:
            behaviour(self, *args)

    def goto(self, url: str, wait_until: str = "load", **_kwargs):
        self.url = url
        self._behave("goto", url)
        return object()

    def click(self, selector: str) -> None:
        self._behave("click", selector)

    def fill(self, selector: str, text: str) -> None:
        self._behave("fill", selector)

    def inner_text(self, selector: str = "body") -> str:
        return self.text

    def title(self) -> str:
        return self.title_text

    def locator(self, selector: str) -> FakeLocator:
        has_password = "password" in selector and "password" in self.text.lower()
        return FakeLocator(1 if has_password else 0)


class FakeBackend(BrowserBackend):
    def __init__(
        self, name: str, *, healthy: bool = True, fail_start: bool = False
    ) -> None:
        super().__init__()
        self.name = name
        self.healthy = healthy
        self.fail_start = fail_start
        self.start_count = 0
        self.stop_count = 0
        self.behaviour: dict[str, object] = {}

    def health_check(self) -> bool:
        return self.healthy

    def _open(self) -> FakePage:
        self.start_count += 1
        if self.fail_start:
            raise BackendUnavailable(f"{self.name} cannot start")
        return FakePage(self)

    def _close(self, handle: FakePage) -> None:
        self.stop_count += 1


def _fail(message: str):
    def behaviour(_page, *_args) -> None:
        raise RuntimeError(message)

    return behaviour


def test_backends_are_lazy_until_first_use():
    first = FakeBackend("first")
    second = FakeBackend("second")
    browser = FailoverBrowser([first, second])

    assert first.start_count == second.start_count == 0

    browser.page
    assert first.start_count == 1
    assert second.start_count == 0


def test_no_backend_started_when_first_backend_works():
    first = FakeBackend("first")
    second = FakeBackend("second")
    browser = FailoverBrowser([first, second])

    page = browser.page
    page.goto("https://example.com")
    page.click("#ok")

    assert first.start_count == 1
    assert second.start_count == 0
    assert [step.backend for step in browser.served_steps] == ["first", "first"]
    assert [step.step for step in browser.served_steps] == ["goto", "click"]


def test_failed_navigation_reopens_same_url_in_next_backend():
    first = FakeBackend("first")
    second = FakeBackend("second")
    first.behaviour["goto"] = _fail("navigation crashed")
    browser = FailoverBrowser([first, second])

    browser.page.goto("https://example.com/article")

    assert first.start_count == 1
    assert first.stop_count == 1
    assert second.start_count == 1
    assert second._handle.actions[-1] == ("goto", "https://example.com/article")
    assert [(s.step, s.backend, s.attempt) for s in browser.served_steps] == [
        ("goto", "second", 2)
    ]


def test_missing_selector_reopens_page_then_retries_the_step():
    first = FakeBackend("first")
    second = FakeBackend("second")
    first.behaviour["click"] = _fail("no element matched")
    browser = FailoverBrowser([first, second])

    page = browser.page
    page.goto("https://example.com/form")
    page.click("#submit")

    # goto served by the first backend, the click retried on the second.
    assert second._handle.actions[:2] == [
        ("goto", "https://example.com/form"),
        ("click", "#submit"),
    ]
    assert [(s.step, s.backend) for s in browser.served_steps] == [
        ("goto", "first"),
        ("click", "second"),
    ]


def test_login_wall_stops_instead_of_trying_next_backend():
    first = FakeBackend("first")
    second = FakeBackend("second")

    def login_wall(page: FakePage, _url: str) -> None:
        page.url = "https://example.com/login"
        page.text = "Sign in to continue"
        page.title_text = "Sign in"

    first.behaviour["goto"] = login_wall
    browser = FailoverBrowser([first, second])

    with pytest.raises(LoginWallDetected) as excinfo:
        browser.page.goto("https://example.com/login")

    assert second.start_count == 0
    assert "public" in str(excinfo.value).lower()
    assert "do not transfer" in str(excinfo.value)


def test_login_wall_detected_from_url_alone():
    page = FakePage(FakeBackend("x"))
    page.url = "https://example.com/account/sign-in?next=/dash"
    assert detect_login_wall(page) is not None


def test_password_field_alone_is_not_a_login_wall():
    page = FakePage(FakeBackend("x"))
    page.url = "https://shop.example.com/checkout"
    page.text = "Enter your password to confirm payment"
    assert detect_login_wall(page) is None


def test_unhealthy_backend_is_skipped_without_starting():
    unhealthy = FakeBackend("unhealthy", healthy=False)
    healthy = FakeBackend("healthy")
    browser = FailoverBrowser([unhealthy, healthy])

    browser.page.goto("https://example.com")

    assert unhealthy.start_count == 0
    assert healthy.start_count == 1


def test_backend_that_fails_to_start_falls_through():
    broken = FakeBackend("broken", fail_start=True)
    working = FakeBackend("working")
    browser = FailoverBrowser([broken, working])

    browser.page.goto("https://example.com")

    assert broken.start_count == 1
    assert working.start_count == 1
    assert browser.current_backend == "working"


def test_all_backends_failing_raises_step_failed():
    first = FakeBackend("first")
    second = FakeBackend("second")
    first.behaviour["goto"] = _fail("boom one")
    second.behaviour["goto"] = _fail("boom two")
    browser = FailoverBrowser([first, second])

    with pytest.raises(BrowserStepFailed, match="browser backends failed"):
        browser.page.goto("https://example.com")

    assert first.start_count == second.start_count == 1


def test_no_available_backend_raises_unavailable():
    browser = FailoverBrowser([FakeBackend("dead", healthy=False)])
    with pytest.raises(BackendUnavailable, match="No browser backend available"):
        browser.page


def test_default_backends_are_ordered_and_configurable(monkeypatch):
    monkeypatch.setenv("ULTRON_BROWSER_BACKENDS", "obscura, chromium")
    backends = default_backends()
    assert [backend.name for backend in backends] == ["obscura", "chromium"]

    assert [b.name for b in default_backends("browseros-neo")] == ["browseros-neo"]


def test_default_backends_reject_unknown_name():
    with pytest.raises(ValueError, match="Unknown browser backend"):
        default_backends("netscape")
