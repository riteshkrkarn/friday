# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Multi-engine wrapper — routes requests to the right backend by model name."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from contextvars import ContextVar
from itertools import count
from typing import Any, Dict, List

from friday.core import ai_metering as meter
from friday.core.types import Message
from friday.engine._base import (
    EngineConnectionError,
    InferenceEngine,
)
from friday.engine._stubs import StreamChunk
from friday.engine.cancellation import raise_if_inference_cancelled
from friday.engine.context_budget import route_view
from friday.engine.credit_budget import BUDGETED, PUBLIC_PREFIXES, PUBLIC_PROVIDERS
from friday.engine.quotas import Limited
from friday.engine.recovery import can_switch, recovery, recovery_scope, status_for
from friday.engine.route_health import RouteHealth
from friday.engine.vaaya_privacy import allowed as public_allowed

logger = logging.getLogger(__name__)

# ALLaM is a text fallback. Friday's native tool loop requires a model with
# function calling, even when a smaller model has spare quota.
_TEXT_ONLY = frozenset({"groq/allam-2-7b"})


def fallback_router(engine: Any):
    """Find a MultiEngine behind the standard engine wrappers."""
    from friday.security.guardrails import GuardrailsEngine
    from friday.telemetry.instrumented_engine import InstrumentedEngine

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
        background_model: str = "",
        background_reasoning_model: str = "",
        background_extraction_model: str = "",
        verification_model: str = "",
        rate_limit_only: dict[str, str] | None = None,
    ) -> None:
        self._engines = engines
        self._fallbacks = list(fallbacks or [])
        self._background_model = background_model
        self._verification_model = verification_model
        self._task_models = {
            "reasoning": background_reasoning_model,
            "extraction": background_extraction_model,
        }
        self._rate_limit_only = rate_limit_only or {}
        self._active_model: ContextVar[str] = ContextVar(
            f"multi_engine_model_{id(self)}", default=""
        )
        self._model_map: Dict[str, InferenceEngine] = {}
        self._model_key_map: Dict[str, str] = {}
        self._health = RouteHealth(self._fallbacks)
        self._public_turns = {key: count() for key in PUBLIC_PROVIDERS}
        self._refresh_map()

    def uses_fallbacks(self, model: str) -> bool:
        return any(name == model for name, _ in self._fallbacks)

    def verification_model_for(self, requested: str) -> str:
        """Only review foreground drafts requested through the Groq primary."""
        if (
            self._verification_model
            and self._fallbacks
            and requested == self._fallbacks[0][0]
            and requested.startswith("groq/")
            and self.active_model().startswith(
                ("groq/", "cloudflare/", *PUBLIC_PREFIXES)
            )
            and not meter.is_background()
        ):
            return self._verification_model
        return ""

    def active_model(self) -> str:
        """Return the model used by the latest call in this request context."""
        return self._active_model.get()

    def reset_active_model(self) -> None:
        self._active_model.set("")

    def restore_active_model(self, context) -> None:
        """Bring the provider choice back from a completed inference worker."""
        self._active_model.set(context.get(self._active_model, ""))

    def _routes(
        self, model: str, *, background: bool = False, kind: str = "text",
        public: bool = False,
    ) -> list[tuple[str, InferenceEngine]]:
        """Resolve the requested model, then only explicitly configured fallbacks."""
        routes: list[tuple[str, InferenceEngine]] = []
        try:
            routes.append((model, self._engine_for(model)))
        except ValueError:
            if not self.uses_fallbacks(model):
                raise
        if self.uses_fallbacks(model) and not model.startswith(PUBLIC_PREFIXES):
            start = next(
                i for i, (name, _) in enumerate(self._fallbacks) if name == model
            )
            seen = {model} if routes else set()
            for pos, (name, key) in enumerate(self._fallbacks):
                limited = self._rate_limit_only.get(name)
                if pos < start and not (limited and model.startswith(limited + "/")):
                    continue
                if name in seen:
                    continue
                if key == "sarvam" or name.startswith("sarvam/"):
                    continue  # Only an explicit model selection may spend the grant.
                if key in PUBLIC_PROVIDERS and (
                    not public or background or not model.startswith("groq/")
                ):
                    continue
                if name in _TEXT_ONLY and kind in ("tools", "stream_tools"):
                    continue
                candidate = next(
                    (engine for k, engine in self._engines if k == key), None
                )
                if candidate is None or not candidate.can_serve(name):
                    continue
                routes.append((name, candidate))
                seen.add(name)
            # Rank only general fallbacks. A task model must never be promoted
            # into a foreground conversation by a fast background response.
            self._health.prioritize(routes, kind)
            if background and start == 0 and self._background_model:
                # Prepend the routine model, then any task-specific choice.
                # Only consider discovered owners. Never guess a provider for
                # a missing model, or redirect an explicit non-primary model.
                task_model = self._task_models.get(meter.background_task() or "")
                for name in (self._background_model, task_model):
                    if not name or name.startswith(PUBLIC_PREFIXES):
                        continue
                    owner = self._model_map.get(name)
                    if owner is None or not owner.can_serve(name):
                        continue
                    routes = [(name, owner)] + [r for r in routes if r[0] != name]
        if not routes:
            raise EngineConnectionError(f"No configured engine can serve {model!r}")
        return routes

    def _switch(self, exc, routes, index, budget):
        current = routes[index][0]
        if isinstance(exc, Limited) and (
            current == self._background_model
            or current in self._task_models.values()
            or current in self._rate_limit_only
            or current.startswith(PUBLIC_PREFIXES)
        ):
            # No HTTP attempt. A smaller task model may still fit, and the
            # primary keeps its normal recovery allowance and 429 route.
            return index + 1 < len(routes)
        limited = status_for(exc) == 429
        quotas = getattr(meter.current(), "quotas", None)
        groq_limit = (
            limited
            and current.startswith("groq/")
            and getattr(quotas, "groq_per_model", False) is True
        )
        if self._rate_limit_only or groq_limit or current.startswith("groq/"):
            # On a model-specific limit prefer the other tool-capable Groq
            # models. Keep the 120B overflow route ahead of text-only ALLaM.
            siblings = []
            choices = []
            text_only = []
            public = []
            ordinary = []
            for name, engine in routes[index + 1 :]:
                provider = self._rate_limit_only.get(name)
                if provider:
                    if limited and current.startswith(provider + "/"):
                        choices.append((name, engine))
                elif name.startswith(PUBLIC_PREFIXES):
                    public.append((name, engine))
                elif groq_limit and name.startswith("groq/"):
                    group = text_only if name in _TEXT_ONLY else siblings
                    group.append((name, engine))
                else:
                    ordinary.append((name, engine))
            # One candidate per shared account. A local budget denial can
            # advance to the next gateway without another network retry.
            if public and not siblings:
                groups = {}
                for route in public:
                    if self._health.ready(route[0]):
                        groups.setdefault(route[0].partition("/")[0], []).append(route)
                public = [
                    ready[next(self._public_turns[key]) % len(ready)]
                    for key, ready in groups.items()
                ]
            routes[index + 1 :] = siblings + choices + public + text_only + ordinary
        # Local refusals advance the list without consuming the shared retry.
        # can_switch can reorder candidates to avoid a rate-limited provider.
        remaining = routes[index:]
        allowed = can_switch(exc, remaining, 0, budget, model_limit=groq_limit)
        routes[index:] = remaining
        return allowed

    def _refresh_map(self) -> None:
        model_map: Dict[str, InferenceEngine] = {}
        key_map: Dict[str, str] = {}
        configured = dict(self._fallbacks)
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
                # A proxy advertising a budgeted gateway ID must never
                # bypass its provider's admission check or model allowlist.
                prefix = model_id.partition("/")[0]
                if prefix in BUDGETED and key != prefix:
                    continue
                # A general proxy can also advertise the profile's default
                # model. Do not let discovery order replace its named owner.
                if key_map.get(model_id) == configured.get(model_id, ""):
                    continue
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
    @recovery_scope()
    def generate(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        _verification_timeout: float | None = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        raise_if_inference_cancelled()
        if _verification_timeout is not None:
            # A second opinion must never fall back to the drafter, advance
            # recovery, or change the model attributed to the conversation.
            if (
                model != self._verification_model
                or (model, "nim") not in self._fallbacks
                or self._model_key_map.get(model) != "nim"
                or kwargs.get("tools")
            ):
                raise EngineConnectionError("Configured NIM verifier unavailable")
            return self._model_map[model].generate(
                messages, model=model, temperature=0, max_tokens=max_tokens,
                _verification_timeout=_verification_timeout,
            )
        budget = recovery()
        kind = "tools" if kwargs.get("tools") else "text"
        public = public_allowed(messages)
        selected = budget.selected.get(model, model)
        # A web-search follow-up may reuse a successful recovery only after
        # independently passing the public-turn checks for the new messages.
        if selected.startswith(PUBLIC_PREFIXES) and not public:
            selected = model
        routes = self._routes(
            selected,
            background=meter.is_background() and model not in budget.selected,
            kind=kind, public=public,
        )
        for index, (candidate, engine) in enumerate(routes):
            raise_if_inference_cancelled()
            self._active_model.set(candidate)
            started = self._health.clock()
            try:
                with meter.attempt_kind("fallback" if index else None):
                    # Refit from the same policy-checked inputs on each
                    # candidate. No tool replay or reuse of a smaller view.
                    view = route_view(messages, candidate, engine, max_tokens, kwargs)
                    result = engine.generate(
                        view,
                        model=candidate,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        **kwargs,
                    )
                raise_if_inference_cancelled()
                if result.get("finish_reason") in (None, "stop", "tool_calls"):
                    elapsed = self._health.clock() - started
                    self._health.success(candidate, kind, elapsed)
                if self.uses_fallbacks(model):
                    result["model"] = candidate
                    if index and self.uses_fallbacks(candidate):
                        budget.selected[model] = candidate
                return result
            except Exception as exc:
                raise_if_inference_cancelled()
                self._health.failure(candidate, exc)
                if not self._switch(exc, routes, index, budget):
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
        budget = recovery()
        kind = "stream_tools" if kwargs.get("tools") else "stream"
        routes = self._routes(
            model, background=meter.is_background(), kind=kind,
            public=public_allowed(messages),
        )
        for index, (candidate, engine) in enumerate(routes):
            raise_if_inference_cancelled()
            self._active_model.set(candidate)
            emitted = False
            started = self._health.clock()
            try:
                stream = engine.stream(
                    messages,
                    model=candidate,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs,
                )
                async for token in meter.routed_stream(stream, index):
                    raise_if_inference_cancelled()
                    if not emitted:
                        first = self._health.clock() - started
                    emitted = True
                    yield token
                raise_if_inference_cancelled()
                if emitted:
                    self._health.success(candidate, kind, first)
                return
            except Exception as exc:
                raise_if_inference_cancelled()
                self._health.failure(candidate, exc)
                if emitted or not self._switch(exc, routes, index, budget):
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
        budget = recovery()
        kind = "stream_tools" if kwargs.get("tools") else "stream"
        routes = self._routes(
            model, background=meter.is_background(), kind=kind,
            public=public_allowed(messages),
        )
        for index, (candidate, engine) in enumerate(routes):
            raise_if_inference_cancelled()
            self._active_model.set(candidate)
            emitted = False
            started = self._health.clock()
            try:
                stream = engine.stream_full(messages, model=candidate, **kwargs)
                async for chunk in meter.routed_stream(stream, index):
                    raise_if_inference_cancelled()
                    if not emitted:
                        first = self._health.clock() - started
                    emitted = True
                    yield chunk
                raise_if_inference_cancelled()
                if emitted:
                    self._health.success(candidate, kind, first)
                return
            except Exception as exc:
                raise_if_inference_cancelled()
                self._health.failure(candidate, exc)
                if emitted or not self._switch(exc, routes, index, budget):
                    raise
                logger.warning(
                    "Model %s failed; trying configured fallback %s",
                    candidate,
                    routes[index + 1][0],
                )

    def list_models(self) -> List[str]:
        self._refresh_map()
        return list(self._model_map.keys())

    def cached_models(self, engine_key: str) -> list[str]:
        """List discovered models without triggering remote discovery."""
        return [m for m, key in self._model_key_map.items() if key == engine_key]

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
