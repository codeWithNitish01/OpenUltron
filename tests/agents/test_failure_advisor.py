"""Unit tests for the failure advisor: packet, model choice, attempt cap."""

from __future__ import annotations

from ultron.agents.failure_advisor import (
    DEFAULT_MAX_ATTEMPTS,
    FailureAdvisor,
    advisor_enabled,
    build_failure_packet,
    format_failure_packet,
    pick_advisor_model,
)


def _packet(**overrides):
    kwargs = dict(
        task="Fix the failing checkout flow",
        tool_calls=[],
        error="HTTP 500 from payments service",
        environment={"model": "gpt-x", "agent_type": "operative"},
    )
    kwargs.update(overrides)
    return build_failure_packet(**kwargs)


class TestPacketBuilder:
    def test_keeps_task_error_and_environment(self):
        packet = _packet()
        assert packet["task"] == "Fix the failing checkout flow"
        assert packet["error"] == "HTTP 500 from payments service"
        assert packet["environment"]["model"] == "gpt-x"

    def test_only_the_last_tool_calls_survive(self):
        calls = [
            {"tool": f"tool{i}", "arguments": "{}", "success": True, "output": "ok"}
            for i in range(10)
        ]
        packet = build_failure_packet("task", calls, "boom", max_tool_calls=3)
        assert [c["tool"] for c in packet["tool_calls"]] == ["tool7", "tool8", "tool9"]

    def test_tool_outputs_are_truncated(self):
        packet = build_failure_packet(
            "task",
            [{"tool": "read", "success": False, "output": "x" * 5000}],
            "boom",
            output_chars=100,
        )
        output = packet["tool_calls"][0]["output"]
        assert len(output) == 100
        assert output.endswith("...")

    def test_error_is_truncated(self):
        packet = build_failure_packet("task", [], "e" * 5000, error_chars=50)
        assert len(packet["error"]) == 50

    def test_accepts_trace_and_manager_shapes(self):
        packet = build_failure_packet(
            "task",
            [
                {"tool": "a", "args": {"q": 1}, "output": "trace-shape"},
                {"tool": "b", "arguments": "{}", "result": "manager-shape"},
            ],
            "boom",
        )
        assert packet["tool_calls"][0]["arguments"] == "{'q': 1}"
        assert packet["tool_calls"][0]["output"] == "trace-shape"
        assert packet["tool_calls"][1]["output"] == "manager-shape"

    def test_format_fills_the_template(self):
        text = format_failure_packet(_packet())
        assert "Fix the failing checkout flow" in text
        assert "HTTP 500 from payments service" in text
        assert "(no tool calls recorded)" in text
        assert "Two or three concrete alternative approaches" in text


class TestAdvisorModelChoice:
    def test_prefers_a_different_provider(self):
        picked = pick_advisor_model(
            "openai/gpt-x", ["openai/gpt-x", "anthropic/claude-y"]
        )
        assert picked == "anthropic/claude-y"

    def test_falls_back_to_a_different_model_on_the_same_provider(self):
        picked = pick_advisor_model("openai/gpt-x", ["openai/gpt-x", "openai/gpt-mini"])
        assert picked == "openai/gpt-mini"

    def test_none_when_only_the_failed_model_is_available(self):
        assert pick_advisor_model("openai/gpt-x", ["openai/gpt-x"]) is None

    def test_none_when_no_candidates(self):
        assert pick_advisor_model("openai/gpt-x", []) is None

    def test_attempt_rotates_through_candidates_but_stays_in_range(self):
        candidates = ["anthropic/a", "gemini/b"]
        assert pick_advisor_model("openai/x", candidates, attempt=1) == "anthropic/a"
        assert pick_advisor_model("openai/x", candidates, attempt=2) == "gemini/b"
        assert pick_advisor_model("openai/x", candidates, attempt=9) == "gemini/b"


class TestAttemptCap:
    def test_default_cap(self):
        assert DEFAULT_MAX_ATTEMPTS == 3

    def test_stops_after_max_attempts_and_records_each(self):
        prompts = []

        def complete(prompt, model, max_tokens):
            prompts.append((prompt, model, max_tokens))
            return f"advice {len(prompts)}"

        advisor = FailureAdvisor(
            complete=complete,
            models=["openai/gpt-x", "anthropic/claude-y"],
            failed_model="openai/gpt-x",
            max_attempts=3,
        )
        records = [advisor.advise(_packet()) for _ in range(5)]

        assert len(prompts) == 3
        assert [r.attempt for r in records if r] == [1, 2, 3]
        assert records[3] is None and records[4] is None
        assert advisor.records()[0]["advisor_model"] == "anthropic/claude-y"
        assert advisor.records()[0]["outcome"] == "advised"
        assert all(call[2] == advisor.advisor_max_tokens for call in prompts)

    def test_disabled_never_calls_the_model(self):
        calls = []
        advisor = FailureAdvisor(
            complete=lambda *a: calls.append(a) or "advice",
            models=["m"],
            enabled=False,
        )
        assert advisor.advise(_packet()) is None
        assert calls == []

    def test_advisor_error_is_recorded_and_does_not_raise(self):
        def complete(prompt, model, max_tokens):
            raise RuntimeError("provider down")

        advisor = FailureAdvisor(complete=complete, models=["m"], max_attempts=1)
        record = advisor.advise(_packet())
        assert record is not None
        assert record.outcome == "advisor_error"
        assert "provider down" in record.advice
        assert advisor.can_advise() is False

    def test_max_tokens_caps_the_call(self):
        seen = {}

        def complete(prompt, model, max_tokens):
            seen["max_tokens"] = max_tokens
            return "ok"

        advisor = FailureAdvisor(complete=complete, models=["m"], advisor_max_tokens=64)
        advisor.advise(_packet())
        assert seen["max_tokens"] == 64


class TestExecutorIntegration:
    def _executor(self):
        from unittest.mock import MagicMock

        from ultron.agents.executor import AgentExecutor

        class _Engine:
            def list_models(self):
                return ["openai/gpt-x", "anthropic/claude-y"]

            def generate(self, messages, *, model, **kwargs):
                return {"content": f"advice from {model}"}

        system = MagicMock()
        system.engine = _Engine()
        system.model = "openai/gpt-x"
        return AgentExecutor(manager=MagicMock(), event_bus=MagicMock(), system=system)

    @staticmethod
    def _agent(**config):
        return {
            "id": "a1",
            "name": "Advisor target",
            "agent_type": "monitor_operative",
            "config": {"instruction": "check the site", **config},
        }

    def test_advice_reaches_the_next_attempt_and_is_recorded(self, monkeypatch):
        from ultron.agents._stubs import AgentResult
        from ultron.agents.errors import RetryableError

        executor = self._executor()
        calls = []

        def fake_invoke(agent, *, advice=""):
            calls.append(advice)
            if len(calls) < 2:
                raise RetryableError("boom")
            return AgentResult(content="done")

        monkeypatch.setattr(executor, "_invoke_agent", fake_invoke)
        monkeypatch.setattr("ultron.agents.executor.time.sleep", lambda _s: None)

        result = executor._run_with_retries(
            self._agent(), [{"tool": "web", "success": False, "output": "404"}]
        )

        assert result.content == "done"
        assert calls[0] == ""
        assert "advice from anthropic/claude-y" in calls[1]
        record = executor._failure_records[0]
        assert record["attempt"] == 1
        assert record["advisor_model"] == "anthropic/claude-y"
        assert record["outcome"] == "advised"

    def test_attempt_cap_holds_across_retries(self, monkeypatch):
        import pytest

        from ultron.agents.errors import RetryableError

        executor = self._executor()
        advisor_calls = []

        def fake_invoke(agent, *, advice=""):
            advisor_calls.append(advice)
            raise RetryableError("always fails")

        monkeypatch.setattr(executor, "_invoke_agent", fake_invoke)
        monkeypatch.setattr("ultron.agents.executor.time.sleep", lambda _s: None)

        with pytest.raises(RetryableError):
            executor._run_with_retries(self._agent(failure_advisor={"max_attempts": 1}))

        # 3 tick attempts, but the advisor is asked at most once.
        assert len(advisor_calls) == 3
        assert len(executor._failure_records) == 1


class TestSetting:
    def test_default_is_on(self, monkeypatch):
        monkeypatch.delenv("ULTRON_FAILURE_ADVISOR", raising=False)
        assert advisor_enabled({}) is True
        assert advisor_enabled(None) is True

    def test_config_can_turn_it_off(self, monkeypatch):
        monkeypatch.delenv("ULTRON_FAILURE_ADVISOR", raising=False)
        assert advisor_enabled({"failure_advisor": {"enabled": False}}) is False

    def test_env_kill_switch_wins(self, monkeypatch):
        monkeypatch.setenv("ULTRON_FAILURE_ADVISOR", "0")
        assert advisor_enabled({"failure_advisor": {"enabled": True}}) is False

    def test_env_can_turn_it_on_when_config_is_silent(self, monkeypatch):
        monkeypatch.setenv("ULTRON_FAILURE_ADVISOR", "1")
        assert advisor_enabled({}) is True

    def test_explicit_config_wins_over_env_on(self, monkeypatch):
        # The env switch is an operator kill switch: "0" always wins, but "1" is
        # only a default and does not override an explicit per-agent setting.
        monkeypatch.setenv("ULTRON_FAILURE_ADVISOR", "1")
        assert advisor_enabled({"failure_advisor": {"enabled": False}}) is False
