"""End-to-end tool calling for the local Ollama model (qwen3:4b)."""

from __future__ import annotations

import contextlib
import json
from typing import Any

import httpx
import pytest

from ultron.server import ultron_brain as b


@pytest.fixture(autouse=True)
def _reset_brain_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(b._BRAIN, "model", "")
    monkeypatch.setitem(b._BRAIN, "ms", 0)
    monkeypatch.delitem(b._BRAIN, "t", raising=False)
    # The model is asked of Ollama on use; these tests never depend on one.
    monkeypatch.setattr(b, "_local_model", lambda: "qwen3:4b")


def _exhaust(gen) -> tuple[list[str], dict[str, Any]]:
    chunks: list[str] = []
    while True:
        try:
            chunks.append(next(gen))
        except StopIteration as stop:
            return chunks, stop.value


def _tool(name: str, parameters: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {"name": name, "parameters": parameters or {"type": "object"}},
    }


def test_local_messages_uses_native_shape_for_multiple_tool_calls() -> None:
    messages = [
        {"role": "system", "content": "sys"},
        {
            "role": "assistant",
            "content": "Doing two things.",
            "tool_calls": [
                {
                    "id": "call_a",
                    "type": "function",
                    "function": {
                        "name": "browser_open",
                        "arguments": '{"url": "https://a.example"}',
                    },
                },
                {
                    "id": "call_b",
                    "type": "function",
                    "function": {"name": "web_search", "arguments": {"query": "x"}},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "call_a", "content": "opened a"},
        {"role": "tool", "tool_call_id": "call_b", "content": "found x"},
        # legacy message with no id: falls back to the previous assistant tool name
        {"role": "tool", "content": "legacy result"},
        {"role": "user", "content": "next"},
    ]

    assert b._local_messages(messages) == [
        {"role": "system", "content": "sys"},
        {
            "role": "assistant",
            "content": "Doing two things.",
            "tool_calls": [
                {
                    "function": {
                        "name": "browser_open",
                        "arguments": {"url": "https://a.example"},
                    }
                },
                {"function": {"name": "web_search", "arguments": {"query": "x"}}},
            ],
        },
        {"role": "tool", "content": "opened a", "tool_name": "browser_open"},
        {"role": "tool", "content": "found x", "tool_name": "web_search"},
        {"role": "tool", "content": "legacy result", "tool_name": "web_search"},
        {"role": "user", "content": "next"},
    ]


def test_local_messages_does_not_leak_extra_keys_to_cloud_shape() -> None:
    """Conversion strips OpenAI/cloud-only fields (tool_call_id, ids) and never mutates
    the input conversation, which is still sent to cloud providers."""
    messages = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "status", "arguments": '{"a": 1}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "ok"},
    ]
    before = json.dumps(messages, sort_keys=True)
    converted = b._local_messages(messages)

    assert json.dumps(messages, sort_keys=True) == before
    assert converted[0] == {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"function": {"name": "status", "arguments": {"a": 1}}}],
    }
    assert converted[1] == {"role": "tool", "content": "ok", "tool_name": "status"}
    assert "tool_call_id" not in converted[1]
    assert all(
        set(m) <= {"role", "content", "tool_calls", "tool_name"} for m in converted
    )


def test_local_payload_includes_tools_and_native_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ULTRON_NUM_CTX", raising=False)
    monkeypatch.delenv("ULTRON_LOCAL_MAX_TOKENS", raising=False)
    tools = [_tool("browser_open")]
    messages = [
        {"role": "user", "content": "open example.com"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "browser_open",
                        "arguments": '{"url": "https://example.com"}',
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "Opened"},
    ]

    payload = b._local_payload(messages, stream=True, tools=tools)

    assert payload["tools"] == tools
    assert payload["think"] is False
    assert payload["options"] == {"num_ctx": 8192, "num_predict": 300}
    assert payload["messages"] == [
        {"role": "user", "content": "open example.com"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "function": {
                        "name": "browser_open",
                        "arguments": {"url": "https://example.com"},
                    }
                }
            ],
        },
        {"role": "tool", "content": "Opened", "tool_name": "browser_open"},
    ]


def test_local_stream_parses_tool_calls_across_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []

    class _FakeStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps(
                {
                    "message": {
                        "content": "Opening ",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "function": {
                                    "name": "browser_open",
                                    "arguments": {"url": "https://example.com"},
                                },
                            }
                        ],
                    },
                    "done": False,
                }
            )
            yield json.dumps(
                {
                    "message": {
                        "content": "it now.",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "status",
                                    "arguments": {},
                                }
                            }
                        ],
                    },
                    "done": False,
                }
            )
            yield json.dumps({"message": {"content": ""}, "done": True})

    @contextlib.contextmanager
    def fake_stream(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        seen.append(json)
        assert url == f"{b.LOCAL_URL}/api/chat"
        yield _FakeStreamResp()

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    tools = [_tool("browser_open"), _tool("status")]
    chunks, reply = _exhaust(
        b._local_stream([{"role": "user", "content": "go"}], tools)
    )

    assert chunks == ["Opening ", "it now."]
    assert seen[0]["tools"] == tools
    assert seen[0]["stream"] is True
    assert reply == {
        "role": "assistant",
        "content": "Opening it now.",
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {
                    "name": "browser_open",
                    "arguments": '{"url": "https://example.com"}',
                },
            },
            {
                "id": "call_local_1",
                "type": "function",
                "function": {"name": "status", "arguments": "{}"},
            },
        ],
    }


def test_local_non_stream_parses_tool_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_9",
                            "function": {
                                "name": "browser_open",
                                "arguments": {"url": "https://example.com"},
                            },
                        }
                    ],
                }
            }

    def fake_post(url: str, *, json: dict[str, Any], timeout: Any, **_: Any):
        seen.append(json)
        return _FakeResp()

    monkeypatch.setattr(b.httpx, "post", fake_post)
    tools = [_tool("browser_open")]
    out = b._local([{"role": "user", "content": "go"}], tools)

    assert seen[0]["tools"] == tools
    assert out == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "call_9",
                "type": "function",
                "function": {
                    "name": "browser_open",
                    "arguments": '{"url": "https://example.com"}',
                },
            }
        ],
    }


def test_chat_stream_local_only_calls_ollama_with_tools_no_cloud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    class _FakeStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps(
                {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "function": {
                                    "name": "browser_open",
                                    "arguments": {"url": "https://example.com"},
                                },
                            }
                        ],
                    },
                    "done": True,
                }
            )

    @contextlib.contextmanager
    def fake_stream(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        seen.append((url, json))
        yield _FakeStreamResp()

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    chunks, reply = _exhaust(
        b._chat_stream(
            [{"role": "user", "content": "open example.com"}], local_only=True
        )
    )

    assert [u for u, _ in seen] == [f"{b.LOCAL_URL}/api/chat"]
    # "Local only" sends a short list, not all 42 tools (~4,000 of 8,192 tokens).
    assert sorted(t["function"]["name"] for t in seen[0][1]["tools"]) == sorted(
        b.LOCAL_ONLY_TOOLS
    )
    assert chunks == []
    assert reply["tool_calls"] == [
        {
            "id": "call_1",
            "type": "function",
            "function": {
                "name": "browser_open",
                "arguments": '{"url": "https://example.com"}',
            },
        }
    ]


def test_chat_stream_cloud_failure_falls_back_to_local_with_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(
        b,
        "_endpoint",
        lambda model: (f"{b.OMNIROUTE}/v1/chat/completions", {}, model),
    )

    class _FakeLocalStreamResp:
        def raise_for_status(self) -> None:
            return None

        def iter_lines(self):
            yield json.dumps(
                {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_x",
                                "function": {
                                    "name": "web_search",
                                    "arguments": {"query": "ultron"},
                                },
                            }
                        ],
                    },
                    "done": True,
                }
            )

    @contextlib.contextmanager
    def fake_stream(
        method: str,
        url: str,
        *,
        json: dict[str, Any],
        timeout: Any,
        headers: dict[str, str] | None = None,
    ):
        seen.append((url, json))
        if url == f"{b.LOCAL_URL}/api/chat":
            yield _FakeLocalStreamResp()
            return
        raise httpx.ReadTimeout("cloud timed out")

    monkeypatch.setattr(b.httpx, "stream", fake_stream)
    chunks, reply = _exhaust(
        b._chat_stream([{"role": "user", "content": "search ultron"}])
    )

    assert seen[0][0] == f"{b.OMNIROUTE}/v1/chat/completions"
    assert seen[1][0] == f"{b.LOCAL_URL}/api/chat"
    # After a cloud failure the small model gets no tools: they cost it the
    # question's room and it can't drive the browser anyway.
    assert "tools" not in seen[1][1]
    assert chunks == []
    assert reply["tool_calls"] == [
        {
            "id": "call_x",
            "type": "function",
            "function": {"name": "web_search", "arguments": '{"query": "ultron"}'},
        }
    ]


def test_reply_events_local_only_runs_tool_and_feeds_result_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []
    local_only_flags: list[bool] = []
    run_calls: list[tuple[str, dict[str, Any]]] = []
    tool_round = 0

    def fake_chat_stream(messages, *args, local_only=False, **kwargs):
        local_only_flags.append(local_only)
        nonlocal tool_round
        requests.append(
            {"messages": json.loads(json.dumps(messages)), "local_only": local_only}
        )
        tool_round += 1
        if tool_round == 1:
            return _single_round(
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_local_0",
                            "type": "function",
                            "function": {
                                "name": "browser_open",
                                "arguments": '{"url": "https://example.com"}',
                            },
                        }
                    ],
                }
            )
        return _single_round({"role": "assistant", "content": "Opened example.com."})

    def fake_run_tool(conv: str, name: str, args: dict[str, Any], last: str) -> str:
        run_calls.append((name, args))
        return "Opened https://example.com in the browser."

    monkeypatch.setattr(b, "_chat_stream", fake_chat_stream)
    monkeypatch.setattr(b, "_run_tool", fake_run_tool)
    monkeypatch.setattr(b, "_prefetch", lambda *a, **k: None)
    monkeypatch.setattr(b, "_instant", lambda conv, last: None)
    monkeypatch.setattr(b, "_DRAFTS", {})
    monkeypatch.setattr(b, "_FINAL", {})
    monkeypatch.setattr(b, "_guard_prompt", lambda: "guard")
    monkeypatch.setattr(b, "_self_awareness", lambda: "")
    monkeypatch.setattr(b, "_recent_steps", lambda: "")
    monkeypatch.setattr(b, "_adhd_on", lambda: False)
    monkeypatch.setattr(b, "desktop_control_enabled", lambda: False)

    events = list(
        b.reply_events(
            "conv-local-tools",
            [{"role": "user", "content": "open example.com in your browser"}],
            local_only=True,
        )
    )

    assert run_calls == [("browser_open", {"url": "https://example.com"})]
    assert len(requests) == 2
    assert local_only_flags == [True, True]
    assert all(r["local_only"] for r in requests)
    second_messages = requests[1]["messages"]
    assert any(
        m.get("role") == "tool"
        and m.get("tool_call_id") == "call_local_0"
        and m.get("content") == "Opened https://example.com in the browser."
        for m in second_messages
    )
    assert any(
        m.get("role") == "assistant"
        and m.get("tool_calls")
        and m["tool_calls"][0]["function"]["name"] == "browser_open"
        for m in second_messages
    )
    # The second request, converted for Ollama, carries native tool_name.
    native = b._local_messages(second_messages)
    assert any(
        m.get("role") == "tool"
        and m.get("tool_name") == "browser_open"
        and m.get("content") == "Opened https://example.com in the browser."
        for m in native
    )
    # A tool message without tool_call_id still resolves via the previous tool name.
    legacy = b._local_messages(
        [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "function": {"name": "browser_open", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "content": "done"},
        ]
    )
    assert legacy[1] == {"role": "tool", "content": "done", "tool_name": "browser_open"}
    text = "".join(e for e in events if isinstance(e, str))
    assert "Opened example.com." in text
    assert any(
        isinstance(e, dict)
        and e.get("type") == "tool"
        and e.get("name") == "browser_open"
        for e in events
    )


def _single_round(message: dict[str, Any]):
    """A generator matching _chat_stream: yields nothing, returns *message*."""
    if False:  # pragma: no cover - makes this a generator
        yield ""
    return message
