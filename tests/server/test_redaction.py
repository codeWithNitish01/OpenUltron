"""Secret redaction tests for ultron_safety.redact() (HUD Advanced viewer + tool output)."""

from __future__ import annotations

from pathlib import Path

import pytest

from ultron.server import ultron_safety
from ultron.server.ultron_safety import HIDDEN, looks_secret, redact


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    ultron_safety._FILE_SECRETS_CACHE.update(path=None, stamp=None, values=[])


class TestBasics:
    def test_empty_and_normal_text_unchanged(self) -> None:
        assert redact("") == ""
        assert redact("    ") == "    "
        assert redact("Meeting at 10:30 on 12 March 2026") == "Meeting at 10:30 on 12 March 2026"
        assert redact("Order 1234567812345678 shipped") == "Order 1234567812345678 shipped"
        assert looks_secret("Hello world") is False
        assert looks_secret("Bearer abcdefgh123") is True


class TestPatterns:
    def test_api_key_patterns(self) -> None:
        for raw, gone in [
            ("key sk-or-v1-abcdefghijklmnopqrstuvwx end", "sk-or-v1-abcdefghijklmnopqrstuvwx"),
            ("nvapi-AbCdEfGhIjKlMnOpQrStUvWx12", "nvapi-AbCdEfGhIjKlMnOpQrStUvWx12"),
            ("bot 1234567890:AAHabcdefghijklmnopqrstuvwxyz0123456", "AAHabcdefghijklmnopqrstuvwxyz"),
            ("ghp_abcdefghijklmnopqrstuvwxyz0123", "ghp_abcdefghijklmnopqrstuvwxyz0123"),
            ("AKIAABCDEFGHIJKLMNOP", "AKIAABCDEFGHIJKLMNOP"),
        ]:
            out = redact(raw)
            assert gone not in out, out
            assert HIDDEN in out, out

    def test_labelled_and_otp(self) -> None:
        assert "hunter2" not in redact("my password: hunter2!")
        assert "482913" not in redact("Your OTP is 482913, valid 10 minutes")
        assert "5521" not in redact("verification code: 5521")


class TestBearer:
    def test_bearer_tokens(self) -> None:
        out = redact("Authorization: Bearer abc123def456ghi")
        assert "abc123def456ghi" not in out
        assert HIDDEN in out
        out2 = redact("Bearer abc123def456ghi")
        assert "abc123def456ghi" not in out2
        assert out2 == f"Bearer {HIDDEN}"

    def test_short_bearer_left_alone(self) -> None:
        assert redact("Bearer abc") == "Bearer abc"


class TestCookies:
    def test_cookie_headers_and_pairs(self) -> None:
        out = redact("Cookie: a=b; sessionid=abc123def456; c=d")
        assert "abc123def456" not in out
        assert out.startswith("Cookie: ")
        out2 = redact("Set-Cookie: SID=xyz789abc; Path=/; HttpOnly")
        assert "xyz789abc" not in out2
        out3 = redact("SAPISID=AbCdEfGh1234; HSID=Qwerty9876")
        assert "AbCdEfGh1234" not in out3
        assert "Qwerty9876" not in out3
        out4 = redact("xs=abc123def456")
        assert "abc123def456" not in out4


class TestJson:
    def test_json_secret_fields_redacted(self) -> None:
        text = '{"api_key": "secret-val-123", "username": "admin", "launch_token": "token-12345"}'
        out = redact(text)
        assert "secret-val-123" not in out
        assert "token-12345" not in out
        assert '"username": "admin"' in out
        assert HIDDEN in out

    def test_json_short_value_not_redacted(self) -> None:
        assert redact('{"api_key": "123"}') == '{"api_key": "123"}'

    def test_json_nested_and_escaped(self) -> None:
        text = '{"a": {"session": {"launch_token": "abc12345"}}, "password": "p\\"ass"}'
        out = redact(text)
        assert "abc12345" not in out
        assert "p\\\"ass" not in out


class TestEnvFileAndCloudKeys:
    def test_env_file_lines(self) -> None:
        out = redact("OPENAI_API_KEY=sk-123456789\nULTRON_PROVIDER=custom\nTELEGRAM_BOT_TOKEN=abcde")
        assert "sk-123456789" not in out
        assert "abcde" not in out
        assert "ULTRON_PROVIDER=custom" in out
        assert f"OPENAI_API_KEY={HIDDEN}" in out
        assert f"TELEGRAM_BOT_TOKEN={HIDDEN}" in out

    def test_cloud_keys_file_values_redacted_without_env(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "cloud-keys.env").write_text(
            "NVIDIA_API_KEY=nv-secret-123456789\n"
            "ULTRON_API_KEY=ul-secret-987654321\n"
            "ULTRON_PROVIDER=custom\n",
            encoding="utf-8",
        )
        import ultron.core.paths as paths

        monkeypatch.setattr(paths, "get_config_dir", lambda: tmp_path)
        monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
        monkeypatch.delenv("ULTRON_API_KEY", raising=False)
        out = redact("My NVIDIA key is nv-secret-123456789 and ultron key ul-secret-987654321")
        assert "nv-secret-123456789" not in out
        assert "ul-secret-987654321" not in out
        assert out.count(HIDDEN) == 2

    def test_env_file_values_updates_when_file_changes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        p = tmp_path / "cloud-keys.env"
        p.write_text("OPENAI_API_KEY=first-secret-value\n", encoding="utf-8")
        import ultron.core.paths as paths

        monkeypatch.setattr(paths, "get_config_dir", lambda: tmp_path)
        assert "first-secret-value" not in redact("see first-secret-value")
        p.write_text("OPENAI_API_KEY=second-secret-value\n", encoding="utf-8")
        import os

        os.utime(p, (p.stat().st_atime, p.stat().st_mtime + 5))
        assert "second-secret-value" not in redact("see second-secret-value")
        # the old value no longer leaks either way (it is now hidden as a labelled secret)
        assert "first-secret-value" not in redact("see first-secret-value")


class TestUrlParams:
    def test_query_params(self) -> None:
        url = "https://api.example.com/data?access_token=secret123&key=abc456&user=bob"
        out = redact(url)
        assert "secret123" not in out
        assert "abc456" not in out
        assert "user=bob" in out
        assert f"access_token={HIDDEN}" in out
