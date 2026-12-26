"""Engine discovery — probe running engines and aggregate available models."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Tuple

from ultron.core.config import UltronConfig
from ultron.core.registry import EngineRegistry
from ultron.engine._base import InferenceEngine

logger = logging.getLogger(__name__)

# Map registry keys to config host attribute (None = no host arg)
_HOST_MAP: Dict[str, str | None] = {
    "ollama": "ollama_host",
    "vllm": "vllm_host",
    "llamacpp": "llamacpp_host",
    "sglang": "sglang_host",
    "mlx": "mlx_host",
    "lmstudio": "lmstudio_host",
    "exo": "exo_host",
    "nexa": "nexa_host",
    "uzu": "uzu_host",
    "apple_fm": "apple_fm_host",
    "lemonade": "lemonade_host",
    "cloud": None,
    "litellm": None,
    "gemma_cpp": None,
    # In-process: drives the Apple FM SDK directly, so there is no host.
    "afm": None,
}

# #326: get_engine() used to rebuild the engine (and its HTTP client) and
# health-check it on every call. Build once per config fingerprint and reuse
# for a short TTL; a miss still probes health, so an engine that dies is
# noticed within one TTL rather than on every request.
ENGINE_CACHE_TTL_SECONDS = 60.0
_ENGINE_CACHE_VERSION = 1
_ENGINE_CACHE_MAX_ENTRIES = 32

# (engine_key, model, config fingerprint) -> (engine, expires_at)
_engine_cache: Dict[Tuple[str, str, str], Tuple[InferenceEngine, float]] = {}
_engine_cache_lock = threading.Lock()


def _config_fingerprint(config: UltronConfig) -> str:
    """Hash the settings that change how an engine is constructed.

    Includes every per-engine setting plus the default model (LiteLLM needs
    it at construction). Unrelated sections are excluded so unrelated config
    edits do not needlessly evict a warm engine.
    """
    try:
        payload = {
            "version": _ENGINE_CACHE_VERSION,
            "engine": dataclasses.asdict(config.engine),
            "default_model": config.intelligence.default_model,
        }
        raw = json.dumps(payload, sort_keys=True, default=str)
    except Exception:  # pragma: no cover - defensive: fail closed, not cached
        logger.debug(
            "Could not fingerprint engine config; bypassing cache", exc_info=True
        )
        return ""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cache_lookup(
    engine_key: str, model: str | None, fingerprint: str
) -> InferenceEngine | None:
    """Return a live cached engine, or ``None`` (evicting expired entries)."""
    if not fingerprint:
        return None
    cache_key = (engine_key, model or "", fingerprint)
    with _engine_cache_lock:
        entry = _engine_cache.get(cache_key)
        if entry is None:
            return None
        engine, expires_at = entry
        if time.monotonic() < expires_at:
            return engine
        _engine_cache.pop(cache_key, None)
    return None


def _cache_store(
    engine_key: str,
    model: str | None,
    fingerprint: str,
    engine: InferenceEngine,
) -> None:
    if not fingerprint:
        return
    cache_key = (engine_key, model or "", fingerprint)
    with _engine_cache_lock:
        if len(_engine_cache) >= _ENGINE_CACHE_MAX_ENTRIES:
            oldest = min(_engine_cache, key=lambda item: _engine_cache[item][1])
            _engine_cache.pop(oldest, None)
        _engine_cache[cache_key] = (engine, time.monotonic() + ENGINE_CACHE_TTL_SECONDS)


def _cache_invalidate(engine_key: str, model: str | None, fingerprint: str) -> None:
    if not fingerprint:
        return
    with _engine_cache_lock:
        _engine_cache.pop((engine_key, model or "", fingerprint), None)


def _make_engine(key: str, config: UltronConfig) -> InferenceEngine:
    """Instantiate a registered engine with the appropriate config host."""
    cls = EngineRegistry.get(key)

    # LiteLLM cannot enumerate every model supported by every provider.  Its
    # list_models() contract therefore advertises the configured default
    # model, which must be supplied when discovery constructs the engine.
    if key == "litellm":
        return cls(default_model=config.intelligence.default_model or None)

    # gemma_cpp: pass config fields instead of host
    if key == "gemma_cpp":
        cfg = config.engine.gemma_cpp
        return cls(
            model_path=cfg.model_path or None,
            tokenizer_path=cfg.tokenizer_path or None,
            model_type=cfg.model_type or None,
            num_threads=cfg.num_threads,
        )

    # afm: in-process engine, configured by behaviour rather than a host
    if key == "afm":
        cfg = config.engine.afm
        return cls(
            instructions=cfg.instructions,
            use_case=cfg.use_case,
            guardrails=cfg.guardrails,
            sampling=cfg.sampling,
        )

    host_attr = _HOST_MAP.get(key)
    if host_attr is not None:
        host = getattr(config.engine, host_attr, None)
        if host:
            return cls(host=host)
    return cls()


def _maybe_register_mining_sidecar_engine() -> None:
    """If a mining sidecar exists with a ``vllm_endpoint``, register a derived
    vLLM engine class pointing at it.  Idempotent.  Quiet on error.

    The trigger is the *shape* of the sidecar (presence of ``vllm_endpoint``),
    not the value of its ``provider`` field — this leaves room for future
    non-engine-replacing providers (e.g., a hypothetical cpu-pearl) whose
    sidecars don't include ``vllm_endpoint``.
    """
    try:
        from ultron.mining import Sidecar
        from ultron.mining._constants import SIDECAR_PATH
    except ImportError:
        return

    if EngineRegistry.contains("vllm-pearl-mining"):
        return  # idempotent

    payload = Sidecar.read(SIDECAR_PATH)
    if payload is None:
        return

    endpoint = payload.get("vllm_endpoint")
    model = payload.get("model")
    if not endpoint or not model:
        return  # data-driven gate: no vllm_endpoint → don't register

    from ultron.engine._openai_compat import _OpenAICompatibleEngine

    # Strip a trailing "/v1" path segment so _default_host is the bare
    # base URL and _api_prefix="/v1" combines correctly in request paths.
    api_prefix = "/v1"
    base_url = endpoint.rstrip("/")
    if base_url.endswith(api_prefix):
        base_url = base_url[: -len(api_prefix)]

    _cls = type(
        "VllmPearlMiningEngine",
        (_OpenAICompatibleEngine,),
        {
            "engine_id": "vllm-pearl-mining",
            "_default_host": base_url,
            "_api_prefix": api_prefix,
        },
    )
    EngineRegistry.register_value("vllm-pearl-mining", _cls)


def discover_engines(
    config: UltronConfig,
    *,
    model: str | None = None,
    fingerprint: str | None = None,
    exclude_key: str | None = None,
) -> List[Tuple[str, InferenceEngine]]:
    """Probe registered engines and return ``[(key, instance)]`` for healthy ones.

    Results are sorted with the config default engine first.

    Pass *exclude_key* to omit the default while building fallback
    candidates. When *fingerprint* is given, engines already in the process
    cache are returned from there (and live ones are stored), so a caller
    falling back after a default-engine failure does not rebuild healthy
    engines on every request (#326).
    """
    _maybe_register_mining_sidecar_engine()

    # Probe engines concurrently: each health() does a blocking network
    # check with its own timeout, so a serial loop costs the SUM of all
    # probe timeouts (dead localhost ports especially). Running them in
    # threads collapses that to roughly the slowest single probe. The
    # healthy.sort() below normalizes order, so completion order is
    # irrelevant and the result is identical to the serial version (#263).
    keys = [key for key in EngineRegistry.keys() if key != exclude_key]

    def _probe(key: str) -> Tuple[str, InferenceEngine] | None:
        cached = _cache_lookup(key, model, fingerprint or "")
        if cached is not None and (model is None or cached.can_serve(model)):
            return (key, cached)
        try:
            engine = _make_engine(key, config)
            if engine.health() and (model is None or engine.can_serve(model)):
                if fingerprint:
                    _cache_store(key, model, fingerprint, engine)
                return (key, engine)
        except Exception as exc:
            logger.debug("Engine %r failed during discovery: %s", key, exc)
        return None

    healthy: List[Tuple[str, InferenceEngine]] = []
    if keys:
        with ThreadPoolExecutor(max_workers=len(keys)) as pool:
            for result in pool.map(_probe, keys):
                if result is not None:
                    healthy.append(result)

    default_key = config.engine.default

    def sort_key(item: Tuple[str, Any]) -> Tuple[int, str]:
        return (0 if item[0] == default_key else 1, item[0])

    healthy.sort(key=sort_key)
    return healthy


def discover_models(
    engines: List[Tuple[str, InferenceEngine]],
) -> Dict[str, List[str]]:
    """Call ``list_models()`` on each engine and return a dict."""
    result: Dict[str, List[str]] = {}
    for key, engine in engines:
        try:
            result[key] = engine.list_models()
        except Exception as exc:
            logger.debug("Failed to list models for engine %r: %s", key, exc)
            result[key] = []
    return result


def get_engine(
    config: UltronConfig,
    engine_key: str | None = None,
    model: str | None = None,
) -> Tuple[str, InferenceEngine] | None:
    """Get a specific engine by key, or the default with a named fallback.

    An explicit ``engine_key`` is authoritative and is never silently
    substituted. Default-engine fallback prefers the same local/cloud class
    and logs the selected replacement.

    When *model* is given, an engine is selected only if it can actually
    serve that model (``engine.can_serve(model)``). This stops the cloud
    fallback from being chosen — when the local engine is down — for a model
    whose provider client is missing, which otherwise surfaces as a confusing
    "OpenAI client not available" instead of a helpful "start your local
    engine" message (see #532). When *model* is ``None`` selection stays
    model-agnostic (unchanged behaviour).

    Built engines are cached per (engine key, model, config fingerprint) for
    ``ENGINE_CACHE_TTL_SECONDS`` so repeated requests do not rebuild the
    engine or pay a health round trip each time. A miss (including an expired
    entry) still probes health, so a dead engine is recovered within one TTL.
    Call :func:`clear_engine_cache` after changing settings in a long-lived
    process if you need the change to apply immediately.

    Returns ``(key, engine_instance)`` or ``None`` if no engine is available.
    """

    def _usable(engine: InferenceEngine) -> bool:
        return engine.health() and (model is None or engine.can_serve(model))

    fingerprint = _config_fingerprint(config)

    if engine_key:
        if not EngineRegistry.contains(engine_key):
            logger.warning("Requested engine %r is not registered", engine_key)
            return None
        cached = _cache_lookup(engine_key, model, fingerprint)
        if cached is not None and (model is None or cached.can_serve(model)):
            return engine_key, cached
        if cached is not None:
            _cache_invalidate(engine_key, model, fingerprint)
        try:
            engine = _make_engine(engine_key, config)
            if _usable(engine):
                _cache_store(engine_key, model, fingerprint, engine)
                return engine_key, engine
        except Exception as exc:
            logger.debug("Engine %r health check failed: %s", engine_key, exc)
        logger.warning(
            "Requested engine %r is unavailable%s; no substitute was selected",
            engine_key,
            f" for model {model!r}" if model else "",
        )
        _cache_invalidate(engine_key, model, fingerprint)
        return None

    default_key = config.engine.default
    default_is_cloud: bool | None = None
    if default_key and EngineRegistry.contains(default_key):
        default_cls = EngineRegistry.get(default_key)
        default_is_cloud = bool(getattr(default_cls, "is_cloud", False))
        cached = _cache_lookup(default_key, model, fingerprint)
        if cached is not None and (model is None or cached.can_serve(model)):
            default_is_cloud = bool(getattr(cached, "is_cloud", default_is_cloud))
            return default_key, cached
        if cached is not None:
            _cache_invalidate(default_key, model, fingerprint)
        try:
            engine = _make_engine(default_key, config)
            default_is_cloud = bool(getattr(engine, "is_cloud", default_is_cloud))
            if _usable(engine):
                _cache_store(default_key, model, fingerprint, engine)
                return default_key, engine
        except Exception as exc:
            logger.debug("Engine %r health check failed: %s", default_key, exc)
        _cache_invalidate(default_key, model, fingerprint)

    candidates = list(
        discover_engines(
            config,
            model=model,
            fingerprint=fingerprint,
            exclude_key=default_key,
        )
    )
    if not candidates:
        return None

    chosen: Tuple[str, InferenceEngine] | None = None
    if default_is_cloud is not None:
        chosen = next(
            (
                candidate
                for candidate in candidates
                if bool(getattr(candidate[1], "is_cloud", False)) == default_is_cloud
            ),
            None,
        )
    chosen = chosen or candidates[0]
    chosen_is_cloud = bool(getattr(chosen[1], "is_cloud", False))
    boundary = (
        " across the local/cloud boundary"
        if (default_is_cloud is not None and chosen_is_cloud != default_is_cloud)
        else ""
    )
    logger.warning(
        "Default engine %r is unavailable; using %r%s",
        default_key,
        chosen[0],
        boundary,
    )
    _cache_store(chosen[0], model, fingerprint, chosen[1])
    return chosen


def clear_engine_cache() -> None:
    """Drop all cached engines.

    Call after changing model/host settings in a long-lived process; normally
    the config fingerprint is enough to force a rebuild.
    """
    with _engine_cache_lock:
        _engine_cache.clear()


def engine_cache_size() -> int:
    """Number of cached engine entries (useful for tests/diagnostics)."""
    with _engine_cache_lock:
        return len(_engine_cache)


__all__ = [
    "discover_engines",
    "discover_models",
    "get_engine",
    "clear_engine_cache",
    "engine_cache_size",
]
