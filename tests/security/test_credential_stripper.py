"""Every credential shape the stripper knows, in the shape it really appears in.

The point of these tests is the ones that used to survive: a key is only redacted if its
pattern matches the string a provider actually issues, so each case is written the way
the value shows up in a log, a URL or a config dump rather than as a bare prefix. The
values are made up.
"""

from __future__ import annotations

from ultron.security.credential_stripper import CredentialStripper

stripper = CredentialStripper()


def _gone(text: str, secret: str) -> str:
    result = stripper.strip(text)
    assert secret not in result, result
    assert "[REDACTED:" in result
    return result


def test_strips_an_openai_projects_key():
    _gone(
        "auth failed: sk-proj-abc123def456ghi789jkl012mno345pqr678stu901vwx234",
        "sk-proj-abc123def456",
    )


def test_strips_a_google_api_key():
    _gone("geocode ?key=AIzaSyD-1234567890abcdefghijklmnopqrstu", "AIzaSyD-1234")


def test_strips_a_nvidia_api_key():
    _gone(
        "NVIDIA_API_KEY=nvapi-Ab3dEf6Gh1JkLmNoPqRsTuVwXyZ0123456789_-abc",
        "nvapi-Ab3dEf",
    )


def test_strips_a_groq_api_key():
    _gone("groq: gsk_Ab3dEf6Gh1JkLmNoPqRsTuVwXyZ0123456789abcdefgh", "gsk_Ab3dEf")


def test_strips_a_huggingface_token():
    _gone("token=hf_Ab3dEf6Gh1JkLmNoPqRsTuVwXyZ0123456", "hf_Ab3dEf")


def test_strips_an_elevenlabs_key():
    _gone("elevenlabs sk_0123456789abcdef0123456789abcdef", "sk_0123456789abcdef")


def test_strips_a_telegram_bot_token():
    _gone(
        "telegram: 123456789:AAH4kLmNoPqRsTuVwXyZ0123456789abcde",
        "123456789:AAH4k",
    )


def test_strips_a_key_query_parameter():
    result = _gone(
        "GET https://api.example.com/v1/models?key=abc123SECRETvalue456&x=1",
        "abc123SECRETvalue456",
    )
    assert "?key=[REDACTED:api_key]&x=1" in result


def test_strips_an_ampersand_key_parameter():
    result = _gone("GET /v1/models?x=1&api_key=abc123SECRETvalue456", "abc123SECRET")
    assert "&api_key=[REDACTED:api_key]" in result


def test_strips_a_quoted_json_api_key():
    result = _gone('{"model": "x", "api_key": "abc123SECRETvalue456"}', "abc123SECRET")
    assert '"api_key": "[REDACTED:api_key]"' in result


def test_strips_a_camel_case_json_api_key():
    _gone('{"apiKey": "abc123SECRETvalue456"}', "abc123SECRET")


def test_strips_a_stripe_live_key():
    """`sk_live_` has an underscore after the marker, so `sk-[...]` never saw it."""
    _gone("stripe sk_live_abcd1234efgh", "sk_live_abcd1234")


def test_strips_a_stripe_restricted_key():
    _gone("rk_live_abcd1234efgh", "rk_live_abcd1234")


def test_strips_a_telegram_token_inside_an_api_url():
    """The bot id is preceded by `bot`, not a word boundary: `/bot<id>:<secret>/getMe`."""
    token = "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawa"
    _gone(f"GET https://api.telegram.org/bot{token}/getMe", token)


def test_strips_a_prefixed_json_api_key_field():
    _gone('{"x-api-key": "abc123SECRETvalue456"}', "abc123SECRET")


def test_strips_an_upper_case_json_api_key_field():
    _gone('{"API_KEY": "abc123SECRETvalue456"}', "abc123SECRET")


def test_strips_a_hyphenated_json_api_key_field():
    _gone('{"api-key": "abc123SECRETvalue456"}', "abc123SECRET")


def test_strips_a_json_auth_token_field():
    _gone('{"X-Auth-Token": "abc123SECRETvalue456"}', "abc123SECRET")


def test_strips_a_key_from_an_env_dump():
    _gone("OPENAI_API_KEY=abc123SECRETvalue456", "abc123SECRET")


def test_strips_a_key_from_a_shell_export():
    _gone("export GROQ_API_KEY=abc123SECRETvalue456", "abc123SECRET")


def test_strips_a_password_from_an_env_dump():
    _gone("DB_PASSWORD=abc123SECRETvalue456", "abc123SECRET")


def test_an_env_line_already_redacted_is_left_alone():
    """A second pass must not eat the marker it just wrote."""
    once = stripper.strip("API_KEY=abc123SECRETvalue456")
    assert stripper.strip(once) == once


def test_strips_an_email_address():
    _gone("owner: someone.else@example.com wrote back", "someone.else@example.com")


def test_strips_an_aws_key():
    _gone("using AKIAIOSFODNN7EXAMPLE for access", "AKIAIOSFODNN7EXAMPLE")


def test_strips_a_github_token():
    _gone("token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghij", "ghp_ABCDEF")


def test_strips_a_slack_token():
    _gone("Token: xoxb-1234-5678-abcdefghij", "xoxb-1234")


def test_strips_a_bearer_token():
    _gone("Authorization: Bearer abcdefghijklmnopqrstuvwx", "abcdefghijklmnopqrstuvwx")


def test_preserves_normal_text():
    text = "The function returned 42 results at 127.0.0.1:8000."
    assert stripper.strip(text) == text


def test_a_line_that_merely_mentions_heard_is_not_a_key():
    text = "INFO Heard: open the hud"
    assert "Heard:" in stripper.strip(text)


def test_tool_output_wrapping():
    from ultron.security.credential_stripper import wrap_tool_output

    wrapped = wrap_tool_output("web_search", "found 3 items", success=True)
    assert '<tool_result name="web_search" status="success">' in wrapped
    assert "found 3 items" in wrapped
    assert "</tool_result>" in wrapped
