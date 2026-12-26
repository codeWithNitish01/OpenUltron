"""Server routes for the local attempt ledger, brute-force rounds and ratings.

All endpoints operate on local storage only (``~/.openjarvis`` by default,
overridable via ``OPENJARVIS_HOME``); nothing is sent anywhere.

Routes:
  * ``GET    /v1/attempt-ledger/attempts`` — list ledger entries
  * ``GET    /v1/attempt-ledger/runs/{run_id}`` — run summary
  * ``GET/POST /v1/attempt-ledger/consent/{task_type}`` — stored per-type consent
  * ``POST   /v1/attempt-ledger/brute-force/plan`` — worst-case estimate before a round
  * ``POST   /v1/attempt-ledger/brute-force/run`` — execute a round (the task
    runner must be registered on ``app.state.attempt_ledger_task_runners``)
  * ``POST   /v1/attempt-ledger/ratings`` — attach a satisfaction rating to an attempt
  * ``GET    /v1/attempt-ledger/ratings/aggregates`` — per model/provider aggregates
"""

from __future__ import annotations

import logging
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Annotated

import tomlkit
from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, StrictBool

from ultron.analytics.brute_force import TASK_TYPES, BruteForceService, RunPlan
from ultron.analytics.ledger import AttemptLedger
from ultron.analytics.ratings import Rating, RatingStore
from ultron.core.config import UltronConfig, load_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/attempt-ledger", tags=["attempt-ledger"])


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _service(request: Request) -> BruteForceService:
    cfg = getattr(request.app.state, "config", None) or load_config()
    section = cfg.attempt_ledger
    if not section.default_model:
        # Fall back to the app's default model so a round works without
        # having to repeat the model name under [attempt_ledger].
        intelligence = getattr(cfg, "intelligence", None)
        fallback = getattr(intelligence, "default_model", "") or ""
        if fallback:
            section = replace(section, default_model=fallback)
    return BruteForceService(section, AttemptLedger(section.path or None))


def _task_runners(request: Request) -> dict:
    return getattr(request.app.state, "attempt_ledger_task_runners", None) or {}


def _task_type(task_type: str) -> str:
    if task_type not in TASK_TYPES:
        raise HTTPException(status_code=400, detail=f"unknown task type {task_type!r}")
    return task_type


# --------------------------------------------------------------------------- #
# ledger
# --------------------------------------------------------------------------- #


class AttemptsQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str | None = None
    task_type: str | None = None
    limit: int | None = None


@router.get("/attempts")
def list_attempts(
    request: Request, query: Annotated[AttemptsQuery, Query()] = AttemptsQuery()
) -> dict:
    if query.task_type is not None:
        _task_type(query.task_type)
    service = _service(request)
    entries = service.ledger.attempts(
        run_id=query.run_id,
        task_type=query.task_type,
        limit=query.limit,
    )
    return {"count": len(entries), "attempts": entries}


@router.get("/runs/{run_id}")
def get_run(run_id: str, request: Request) -> dict:
    service = _service(request)
    entries = service.ledger.attempts(run_id=run_id)
    if not entries:
        raise HTTPException(status_code=404, detail=f"run {run_id} not found")
    runs = [r for r in service.ledger.runs() if r["run_id"] == run_id]
    return {"run": runs[0] if runs else None, "attempts": entries}


# --------------------------------------------------------------------------- #
# consent
# --------------------------------------------------------------------------- #


class ConsentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    granted: StrictBool


@router.get("/consent/{task_type}")
def get_consent(task_type: str, request: Request) -> dict:
    _task_type(task_type)
    service = _service(request)
    return {"task_type": task_type, "granted": service.has_consent(task_type)}


@router.post("/consent/{task_type}")
def set_consent(task_type: str, body: ConsentBody, request: Request) -> dict:
    _task_type(task_type)
    cfg = getattr(request.app.state, "config", None) or load_config()
    granted = bool(body.granted)
    path = cfg._config_path
    temporary: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = (
            tomlkit.parse(path.read_text(encoding="utf-8"))
            if path.exists()
            else tomlkit.document()
        )
        if "attempt_ledger" not in doc:
            doc.add("attempt_ledger", tomlkit.table())
        if "consent" not in doc["attempt_ledger"]:
            doc["attempt_ledger"]["consent"] = tomlkit.table()
        doc["attempt_ledger"]["consent"][task_type] = granted
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            handle.write(tomlkit.dumps(doc))
        temporary.replace(path)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("Could not save attempt-ledger consent: %s", exc)
        raise HTTPException(
            status_code=500, detail="Could not save your consent choice."
        ) from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    cfg.attempt_ledger.consent[task_type] = granted
    load_config.cache_clear()
    request.app.state.config = cfg
    return {"task_type": task_type, "granted": granted}


# --------------------------------------------------------------------------- #
# brute force
# --------------------------------------------------------------------------- #


class BruteForcePlanBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_type: str


class BruteForceRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_type: str
    confirmed: StrictBool = False
    allow_side_effects: StrictBool = False


@router.post("/brute-force/plan")
def plan_brute_force(body: BruteForcePlanBody, request: Request) -> dict:
    _task_type(body.task_type)
    service = _service(request)
    plan: RunPlan = service.plan(body.task_type, confirmed=False)
    return {
        "task_type": plan.task_type,
        "models": plan.models,
        "default_only": plan.default_only,
        "candidates": len(plan.models),
        "worst_case_tokens": plan.worst_case_tokens,
        "allowed": plan.allowed,
        "reason": plan.reason,
    }


@router.post("/brute-force/run")
def run_brute_force(body: BruteForceRunBody, request: Request) -> dict:
    _task_type(body.task_type)
    service = _service(request)
    confirmed = bool(body.confirmed)
    task_fn = _task_runners(request).get(body.task_type)
    if confirmed and task_fn is None:
        # An unconfirmed round is refused before any runner is needed; only
        # a round that would actually start requires a registered runner.
        raise HTTPException(
            status_code=501,
            detail=f"No task runner registered for task type {body.task_type}",
        )
    result = service.execute(
        body.task_type,
        task_fn or (lambda model, state: {}),
        confirmed=confirmed,
        allow_side_effects=bool(body.allow_side_effects),
    )
    return {
        "run_id": result.run_id,
        "task_type": result.task_type,
        "succeeded": result.succeeded,
        "stopped_reason": result.stopped_reason,
        "attempts": len(result.attempts),
        "total_tokens": result.total_tokens,
        "wall_time_seconds": result.wall_time_seconds,
        "attempts_detail": result.attempts,
    }


# --------------------------------------------------------------------------- #
# ratings
# --------------------------------------------------------------------------- #


class RatingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    attempt_id: str
    rating: str  # "up" | "down"
    accuracy: int | None = None  # 1-5 when present
    tags: list[str] = []


@router.post("/ratings", status_code=201)
def post_rating(rating: RatingIn) -> dict:
    if rating.rating not in ("up", "down"):
        raise HTTPException(status_code=400, detail="rating must be 'up' or 'down'")
    if rating.accuracy is not None and not (1 <= int(rating.accuracy) <= 5):
        raise HTTPException(status_code=400, detail="accuracy must be 1-5")
    bad_tags = [
        t for t in rating.tags if t not in ("wrong", "slow", "too_many_attempts")
    ]
    if bad_tags:
        raise HTTPException(status_code=400, detail=f"invalid tags: {bad_tags}")
    try:
        RatingStore().append(
            Rating(
                attempt_id=rating.attempt_id,
                rating=rating.rating,
                accuracy=rating.accuracy,
                tags=list(rating.tags),
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"accepted": True}


@router.get("/ratings/aggregates")
def rating_aggregates(
    request: Request, model: str | None = None, provider: str | None = None
) -> dict:
    service = _service(request)
    rows = RatingStore().aggregates(service.ledger, model=model, provider=provider)
    return {"count": len(rows), "rows": rows}


def configure_ledger_routes(app: FastAPI, cfg: UltronConfig) -> None:
    """Mount the router; kept for symmetry with analytics_routes."""
    app.include_router(router)
    app.state.attempt_ledger_task_runners = {}


__all__ = ["configure_ledger_routes", "router"]
