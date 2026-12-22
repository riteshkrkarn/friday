# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Multi-engine wrapper — routes requests to the right backend by model name."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from contextvars import ContextVar
from typing import Any, Dict, List

import httpx

from openjarvis.core import ai_metering as meter
from openjarvis.core.types import Message
from openjarvis.engine._base import (
    EngineConnectionError,
    EngineContextLengthError,
    InferenceEngine,
)
from openjarvis.engine._stubs import StreamChunk
from openjarvis.engine.cancellation import raise_if_inference_cancelled

logger = logging.getLogger(__name__)


def _can_retry(exc: Exception) -> bool:
    """Retry only provider availability failures, never prompt/guardrail errors."""
    if isinstance(exc, EngineContextLengthError) or getattr(
        exc, "is_context_length_error", False
    ):
        return False
    status = getattr(exc, "status_code", None) or getattr(
        getattr(exc, "response", None), "status_code", None
    )
    if isinstance(status, int):
        return status in (404, 408, 429) or 500 <= status < 600
    return isinstance(
        exc,
        (EngineConnectionError, httpx.TransportError, ConnectionError, TimeoutError),
    ) or type(exc).__name__ in ("APIConnectionError", "APITimeoutError")


def fallback_router(engine: Any):
    """Find a MultiEngine behind the standard engine wrappers."""
    from openjarvis.security.guardrails import GuardrailsEngine
    from openjarvis.telemetry.instrumented_engine import InstrumentedEngine

    current = engine
    while current is not None:
        if isinstance(current, MultiEngine):
            return current
        if isinstance(current, InstrumentedEngine):
            current = current._inner
        elif isinstance(current, GuardrailsEngine):
            current = current._engine
        else:
            break
    return None


class MultiEngine(InferenceEngine):
    """Wraps multiple engines and routes by model name.

    Models from each engine are discovered via ``list_models()``.
    When ``generate()`` or ``stream()`` is called, the model name
    is looked up to find which engine owns it.
    """

    engine_id = "multi"

    def __init__(
        self,
        engines: list[tuple[str, InferenceEngine]],
        *,
        fallbacks: list[tuple[str, str]] | None = None,
    ) -> None:
        self._engines = engines
        self._fallbacks = list(fallbacks or [])
        self._active_model: ContextVar[str] = ContextVar(
            f"multi_engine_model_{id(self)}", default=""
        )
        self._model_map: Dict[str, InferenceEngine] = {}
        self._model_key_map: Dict[str, str] = {}
        self._refresh_map()

    def uses_fallbacks(self, model: str) -> bool:
        return any(name == model for name, _ in self._fallbacks)

    def active_model(self) -> str:
        """Return the model used by the latest call in this request context."""
        return self._active_model.get()

    def reset_active_model(self) -> None:
        self._active_model.set("")

    def restore_active_model(self, context) -> None:
        """Bring the provider choice back from a completed inference worker."""
        self._active_model.set(context.get(self._active_model, ""))

    def _routes(self, model: str) -> list[tuple[str, InferenceEngine]]:
        """Resolve the requested model, then only explicitly configured fallbacks."""
        routes: list[tuple[str, InferenceEngine]] = []
        try:
            routes.append((model, self._engine_for(model)))
        except ValueError:
            if not self.uses_fallbacks(model):
                raise
        if self.uses_fallbacks(model):
            start = next(
                i for i, (name, _) in enumerate(self._fallbacks) if name == model
            )
            seen = {model} if routes else set()
            for name, key in self._fallbacks[start:]:
                if name in seen:
                    continue
                candidate = next(
                    (engine for k, engine in self._engines if k == key), None
                )
                if candidate is None or not candidate.can_serve(name):
                    continue
                routes.append((name, candidate))
                seen.add(name)
        if not routes:
            raise EngineConnectionError(f"No configured engine can serve {model!r}")
        return routes

    def _refresh_map(self) -> None:
        model_map: Dict[str, InferenceEngine] = {}
        key_map: Dict[str, str] = {}
        for key, engine in self._engines:
            try:
                model_ids = engine.list_models()
            except Exception as exc:
                logger.debug("Failed to list models for %s: %s", key, exc)
                # A transient discovery outage must not erase known ownership
                # and let a private org/model request switch to a cloud route.
                model_ids = [
                    model
                    for model, owner in self._model_map.items()
                    if owner is engine and self._model_key_map.get(model) == key
                ]
            for model_id in model_ids:
                model_map[model_id] = engine
                key_map[model_id] = key
        self._model_map = model_map
        self._model_key_map = key_map

    _CLOUD_PREFIXES = (
        "gpt-",
        "o1-",
        "o3-",
        "o4-",
        "claude-",
        "gemini-",
        "openrouter/",
        "groq/",
    )

    def _engine_for(self, model: str) -> InferenceEngine:
        """Find the engine that owns a model, refreshing the map once if needed."""
        engine = self._model_map.get(model)
        if engine is not None:
            return engine
        # Refresh and retry (a new model may have been pulled)
        self._refresh_map()
        engine = self._model_map.get(model)
        if engine is not None:
            return engine
        # If model looks like a cloud model, route to the cloud engine
        # rather than falling back to the local engine (which would 404).
        if any(model.startswith(p) for p in self._CLOUD_PREFIXES):
            for key, eng in self._engines:
                if key == "cloud":
                    logger.info("Routing cloud model %r to cloud engine", model)
                    return eng
        # Non-cloud models: do NOT silently fall back to cloud. A transient
        # vLLM outage during a long agentic run would otherwise route every
        # call to cloud, producing confusing "invalid model ID" errors
        # across all tasks.
        raise ValueError(
            f"Model {model!r} not found in any engine "
            f"(known: {', '.join(sorted(self._model_map.keys())) or '<none>'}). "
            f"Check that the expected backend (e.g. vLLM server) is reachable."
        )

    @meter.scope()
    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        raise_if_inference_cancelled()
        routes = self._routes(model)
        for index, (candidate, engine) in enumerate(routes):
            raise_if_inference_cancelled()
            self._active_model.set(candidate)
            try:
                result = engine.generate(
                    messages,
                    model=candidate,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs,
                )
                raise_if_inference_cancelled()
                if self.uses_fallbacks(model):
                    result["model"] = candidate
                return result
            except Exception as exc:
                raise_if_inference_cancelled()
                if index == len(routes) - 1 or not _can_retry(exc):
                    raise
                logger.warning(
                    "Model %s failed; trying configured fallback %s",
                    candidate,
                    routes[index + 1][0],
                )
        raise AssertionError("unreachable")

    @meter.stream_run
    async def stream(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        raise_if_inference_cancelled()
        routes = self._routes(model)
        for index, (candidate, engine) in enumerate(routes):
            raise_if_inference_cancelled()
            self._active_model.set(candidate)
            emitted = False
            try:
                async for token in engine.stream(
                    messages,
                    model=candidate,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs,
                ):
                    raise_if_inference_cancelled()
                    emitted = True
                    yield token
                raise_if_inference_cancelled()
                return
            except Exception as exc:
                raise_if_inference_cancelled()
                if emitted or index == len(routes) - 1 or not _can_retry(exc):
                    raise
                logger.warning(
                    "Model %s failed; trying configured fallback %s",
                    candidate,
                    routes[index + 1][0],
                )

    @meter.stream_run
    async def stream_full(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        **kwargs: Any,
    ) -> AsyncIterator["StreamChunk"]:
        """Delegate stream_full() to the engine that owns the model."""
        raise_if_inference_cancelled()
        routes = self._routes(model)
        for index, (candidate, engine) in enumerate(routes):
            raise_if_inference_cancelled()
            self._active_model.set(candidate)
            emitted = False
            try:
                async for chunk in engine.stream_full(
                    messages, model=candidate, **kwargs
                ):
                    raise_if_inference_cancelled()
                    emitted = True
                    yield chunk
                raise_if_inference_cancelled()
                return
            except Exception as exc:
                raise_if_inference_cancelled()
                if emitted or index == len(routes) - 1 or not _can_retry(exc):
                    raise
                logger.warning(
                    "Model %s failed; trying configured fallback %s",
                    candidate,
                    routes[index + 1][0],
                )

    def list_models(self) -> List[str]:
        self._refresh_map()
        return list(self._model_map.keys())

    def engine_key_for(self, model: str) -> str | None:
        """Return the registry key of the engine advertising *model*."""
        key = self._model_key_map.get(model)
        if key is not None:
            return key
        self._refresh_map()
        return self._model_key_map.get(model)

    def health(self) -> bool:
        return any(engine.health() for _key, engine in self._engines)

    def close(self) -> None:
        for _key, engine in self._engines:
            engine.close()


__all__ = ["MultiEngine"]
