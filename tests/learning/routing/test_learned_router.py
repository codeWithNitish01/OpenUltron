"""Tests for LearnedRouterPolicy (merged trace-driven + SFT routing)."""

from __future__ import annotations

import time
from pathlib import Path

from ultron.core.types import StepType, Trace, TraceStep
from ultron.learning._stubs import RoutingContext
from ultron.learning.routing.learned_router import LearnedRouterPolicy
from ultron.traces.analyzer import TraceAnalyzer
from ultron.traces.store import TraceStore


def _make_trace(
    query: str = "test",
    model: str = "qwen3:8b",
    outcome: str | None = "success",
    feedback: float | None = 0.8,
) -> Trace:
    now = time.time()
    return Trace(
        query=query,
        agent="orchestrator",
        model=model,
        engine="ollama",
        result="result",
        outcome=outcome,
        feedback=feedback,
        started_at=now,
        ended_at=now + 0.5,
        total_tokens=100,
        total_latency_seconds=0.5,
        steps=[
            TraceStep(
                step_type=StepType.GENERATE,
                timestamp=now,
                duration_seconds=0.5,
                output={"tokens": 100},
            ),
        ],
    )


class TestLearnedRouterPolicy:
    def test_registered_as_learned(self) -> None:
        from ultron.core.registry import RouterPolicyRegistry
        from ultron.learning.routing.learned_router import ensure_registered

        ensure_registered()
        assert RouterPolicyRegistry.contains("learned")

    def test_fallback_no_traces(self) -> None:
        policy = LearnedRouterPolicy(default_model="qwen3:8b")
        ctx = RoutingContext(query="hello")
        assert policy.select_model(ctx) == "qwen3:8b"

    def test_fallback_chain(self) -> None:
        policy = LearnedRouterPolicy(
            default_model="missing",
            fallback_model="llama3:8b",
            available_models=["llama3:8b"],
        )
        ctx = RoutingContext(query="hello")
        assert policy.select_model(ctx) == "llama3:8b"

    def test_update_from_traces(self, tmp_path: Path) -> None:
        store = TraceStore(tmp_path / "test.db")
        for _ in range(6):
            store.save(
                _make_trace(
                    query="def foo(): pass",
                    model="codestral",
                    outcome="success",
                    feedback=0.9,
                )
            )
        for _ in range(6):
            store.save(
                _make_trace(
                    query="def bar(): return 1",
                    model="qwen3:8b",
                    outcome="failure",
                    feedback=0.3,
                )
            )

        analyzer = TraceAnalyzer(store)
        policy = LearnedRouterPolicy(
            analyzer=analyzer,
            default_model="qwen3:8b",
        )
        policy.min_samples = 3
        result = policy.update_from_traces()
        assert result["updated"] is True

        ctx = RoutingContext(query="import os; def main(): pass")
        assert policy.select_model(ctx) == "codestral"
        store.close()

    def test_update_from_traces_ignores_unlabeled_samples(self, tmp_path: Path) -> None:
        store = TraceStore(tmp_path / "test.db")
        for _ in range(5):
            store.save(
                _make_trace(
                    query="hello",
                    model="unlabeled-model",
                    outcome=None,
                    feedback=None,
                )
            )

        policy = LearnedRouterPolicy(
            analyzer=TraceAnalyzer(store),
            default_model="fallback",
        )
        policy.min_samples = 1
        result = policy.update_from_traces()

        assert result["updated"] is False
        assert result["reason"] == "no evaluated traces"
        assert policy.policy_map == {}
        assert policy.select_model(RoutingContext(query="hello")) == "fallback"
        store.close()

    def test_policy_map_readable(self, tmp_path: Path) -> None:
        store = TraceStore(tmp_path / "test.db")
        for _ in range(5):
            store.save(
                _make_trace(
                    query="hello",
                    model="small-model",
                    outcome="success",
                )
            )

        analyzer = TraceAnalyzer(store)
        policy = LearnedRouterPolicy(analyzer=analyzer, default_model="default")
        policy.min_samples = 3
        policy.update_from_traces()

        pmap = policy.policy_map
        assert isinstance(pmap, dict)
        assert "short" in pmap
        assert pmap["short"] == "small-model"
        store.close()

    def test_observe_online_requires_per_model_samples_and_reassesses(self) -> None:
        policy = LearnedRouterPolicy(default_model="default")
        policy.min_samples = 2
        context = RoutingContext(query="hello")

        policy.observe("hello", "unlabeled-model", None, None)
        policy.observe("hello", "fast-model", "success", 0.9)
        policy.observe("hello", "slow-model", "success", 0.9)
        assert policy.select_model(context) == "default"
        assert policy.policy_map == {}

        policy.observe("hello", "fast-model", "success", 0.8)
        assert policy.select_model(context) == "fast-model"

        policy.observe("hello", "slow-model", None, 1.0)
        assert policy.select_model(context) == "slow-model"

    def test_batch_update_uses_labeled_per_model_minimum(self) -> None:
        from unittest.mock import MagicMock

        policy = LearnedRouterPolicy(default_model="fallback")
        policy.min_samples = 3
        mock_store = MagicMock()
        mock_store.list_traces.return_value = [
            *[
                _make_trace(
                    query=f"hello {i}",
                    model="candidate",
                    outcome=None,
                    feedback=None,
                )
                for i in range(5)
            ],
            *[
                _make_trace(
                    query="hello",
                    model="candidate",
                    outcome="success",
                    feedback=0.9,
                )
                for _ in range(2)
            ],
            *[
                _make_trace(
                    query="hello",
                    model="qualified",
                    outcome="failure",
                    feedback=0.1,
                )
                for _ in range(3)
            ],
        ]

        result = policy.update(mock_store)

        assert result["updated"] is True
        assert policy.select_model(RoutingContext(query="hello")) == "qualified"
        mock_store.list_traces.assert_called_once_with(limit=10_000)

    def test_batch_update(self) -> None:
        """Test the batch update() method inherited from SFT routing logic."""
        from unittest.mock import MagicMock

        policy = LearnedRouterPolicy(default_model="default")
        mock_store = MagicMock()
        mock_store.list_traces.return_value = [
            _make_trace(
                query="def foo(): pass",
                model="code-model",
                outcome="success",
                feedback=0.9,
            ),
            _make_trace(
                query="def bar(): pass",
                model="code-model",
                outcome="success",
                feedback=0.85,
            ),
            _make_trace(
                query="def baz(): pass",
                model="code-model",
                outcome="success",
                feedback=0.88,
            ),
            _make_trace(
                query="def qux(): pass",
                model="code-model",
                outcome="success",
                feedback=0.92,
            ),
            _make_trace(
                query="def quux(): pass",
                model="code-model",
                outcome="success",
                feedback=0.87,
            ),
        ]
        result = policy.update(mock_store)
        assert isinstance(result, dict)
        assert "policy_map" in result
