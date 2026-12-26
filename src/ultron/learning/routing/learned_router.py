"""Learned router policy — trace-driven query_class -> model mapping.

Merges the runtime ``select_model()`` logic from ``TraceDrivenPolicy``
with the batch ``update()`` logic from ``SFTRouterPolicy`` into a single
class registered as ``"learned"`` in ``RouterPolicyRegistry``.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional

from ultron.core.registry import RouterPolicyRegistry
from ultron.core.types import RoutingContext
from ultron.learning._stubs import RouterPolicy
from ultron.learning.routing._utils import classify_query

logger = logging.getLogger(__name__)


def _evaluated_score(
    outcome: Optional[str],
    feedback: Optional[float],
) -> Optional[float]:
    """Return a normalized score only when a trace has an evaluation signal."""
    weighted_score = 0.0
    total_weight = 0.0

    if isinstance(outcome, str) and outcome.strip():
        weighted_score += 0.6 if outcome == "success" else 0.0
        total_weight += 0.6

    if feedback is not None:
        try:
            feedback_value = float(feedback)
        except (TypeError, ValueError):
            feedback_value = float("nan")
        if math.isfinite(feedback_value) and 0.0 <= feedback_value <= 1.0:
            weighted_score += 0.4 * feedback_value
            total_weight += 0.4

    if total_weight == 0.0:
        return None
    return weighted_score / total_weight


class LearnedRouterPolicy(RouterPolicy):
    """Trace-driven router that learns query_class -> model mappings.

    Implements ``RouterPolicy.select_model()`` for runtime routing AND
    provides ``update_from_traces()`` / ``observe()`` for learning from traces,
    plus ``update()`` for batch learning from a trace store.
    """

    def __init__(
        self,
        analyzer: Optional[Any] = None,
        *,
        available_models: Optional[List[str]] = None,
        default_model: str = "",
        fallback_model: str = "",
    ) -> None:
        self._analyzer = analyzer
        self._available = available_models or []
        self._default = default_model
        self._fallback = fallback_model
        self._policy_map: Dict[str, str] = {}
        self._confidence: Dict[str, int] = {}
        self._model_scores: Dict[str, Dict[str, _ModelScore]] = {}
        self.min_samples: int = 5

    @property
    def policy_map(self) -> Dict[str, str]:
        """Current learned routing decisions (read-only copy)."""
        return dict(self._policy_map)

    def select_model(self, context: RoutingContext) -> str:
        """Select the best model based on learned policy or fallback."""
        query_class = classify_query(context.query)

        if (
            query_class in self._policy_map
            and self._confidence.get(query_class, 0) >= self.min_samples
        ):
            model = self._policy_map[query_class]
            if not self._available or model in self._available:
                return model

        avail = self._available
        if self._default and (not avail or self._default in avail):
            return self._default
        if self._fallback and (not avail or self._fallback in avail):
            return self._fallback
        if self._available:
            return self._available[0]
        return self._default or ""

    def update_from_traces(
        self,
        *,
        since: Optional[float] = None,
        until: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Recompute the policy map from trace history via TraceAnalyzer."""
        if self._analyzer is None:
            return {"error": "no analyzer configured"}

        traces = self._analyzer._store.list_traces(
            since=since, until=until, limit=10_000
        )
        changes, evaluated = self._rebuild(traces)
        if not traces:
            return {"updated": False, "reason": "no traces"}
        if not evaluated:
            return {
                "updated": False,
                "reason": "no evaluated traces",
                "total_traces": len(traces),
                "changes": changes,
            }

        return {
            "updated": True,
            "query_classes": len(self._model_scores),
            "total_traces": len(traces),
            "changes": changes,
        }

    def observe(
        self,
        query: str,
        model: str,
        outcome: Optional[str],
        feedback: Optional[float],
    ) -> None:
        """Record a single observation for online (incremental) updates."""
        score_value = _evaluated_score(outcome, feedback)
        if (
            not model
            or score_value is None
            or (self._available and model not in self._available)
        ):
            return

        qclass = classify_query(query)
        model_scores = self._model_scores.setdefault(qclass, {})
        model_score = model_scores.setdefault(model, _ModelScore())
        model_score.add(score_value)
        self._select_best_model(qclass, model_scores)

    def update(self, trace_store: Any, **kwargs: object) -> Dict[str, Any]:
        """Batch update: analyze trace outcomes and update the policy map.

        This is the batch learning interface (from the old SFTRouterPolicy).
        """
        try:
            traces = trace_store.list_traces(limit=10_000)
        except Exception as exc:
            logger.warning("Learned router update failed: %s", exc)
            return {"updated": False, "reason": "Could not access trace store"}

        changes, evaluated = self._rebuild(traces)

        return {
            "updated": bool(evaluated),
            "changes": {qclass: change["new"] for qclass, change in changes.items()},
            "policy_map": dict(self._policy_map),
        }

    def _rebuild(self, traces: List[Any]) -> tuple[Dict[str, Dict[str, str]], int]:
        old_map = dict(self._policy_map)
        model_scores: Dict[str, Dict[str, _ModelScore]] = {}
        evaluated = 0

        for trace in traces:
            model = trace.model
            if not model or (self._available and model not in self._available):
                continue
            score_value = _evaluated_score(trace.outcome, trace.feedback)
            if score_value is None:
                continue

            qclass = classify_query(trace.query)
            scores = model_scores.setdefault(qclass, {})
            scores.setdefault(model, _ModelScore()).add(score_value)
            evaluated += 1

        self._model_scores = model_scores
        self._policy_map = {}
        self._confidence = {}
        for qclass, scores in model_scores.items():
            self._select_best_model(qclass, scores, previous=old_map.get(qclass))

        changes: Dict[str, Dict[str, str]] = {}
        for qclass in old_map.keys() | self._policy_map.keys():
            old_model = old_map.get(qclass, "")
            new_model = self._policy_map.get(qclass, "")
            if old_model != new_model:
                changes[qclass] = {"old": old_model, "new": new_model}
        return changes, evaluated

    def _select_best_model(
        self,
        qclass: str,
        scores: Dict[str, _ModelScore],
        *,
        previous: Optional[str] = None,
    ) -> None:
        minimum = max(1, int(self.min_samples))
        eligible = [
            (model, score) for model, score in scores.items() if score.count >= minimum
        ]
        if not eligible:
            self._policy_map.pop(qclass, None)
            self._confidence.pop(qclass, None)
            return

        current = previous or self._policy_map.get(qclass)
        model, score = max(
            eligible,
            key=lambda item: (
                item[1].composite_score(),
                item[0] == current,
            ),
        )
        self._policy_map[qclass] = model
        self._confidence[qclass] = score.count


class _ModelScore:
    """Accumulator for per-model scoring during policy update."""

    __slots__ = ("count", "score_sum")

    def __init__(self) -> None:
        self.count = 0
        self.score_sum = 0.0

    def add(self, score: float) -> None:
        self.count += 1
        self.score_sum += score

    def composite_score(self) -> float:
        """Average normalized score of evaluated observations."""
        return self.score_sum / self.count if self.count else 0.0


def ensure_registered() -> None:
    """Register LearnedRouterPolicy if not already present."""
    if not RouterPolicyRegistry.contains("learned"):
        RouterPolicyRegistry.register_value("learned", LearnedRouterPolicy)


ensure_registered()

__all__ = ["LearnedRouterPolicy", "ensure_registered"]
