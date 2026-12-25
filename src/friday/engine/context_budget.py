"""Offline planning for one native Chat generation. Never reserve or send here."""

from __future__ import annotations

import json
import math
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from friday.core import ai_metering as meter
from friday.core.registry import ModelRegistry
from friday.engine._base import estimate_prompt_tokens, messages_to_dicts
from friday.engine.credit_budget import PUBLIC_PREFIXES, PUBLIC_PROVIDERS
from friday.engine.quotas import Quotas


def count(model, messages, tools=()):
    """Estimate the serialized text including framing, arguments and schemas.

    Local planning coefficients, not claims about provider tokenizers. Give
    non-ASCII and JSON-heavy traffic more room than the legacy chars/4 rule.
    No tokenizer downloads, model calls or transmission of chat text.
    """
    payload = {"messages": messages_to_dicts(messages)}
    if tools:
        payload["tools"] = tools
    wire = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    density = 4 if "/openai/gpt-oss-" in model else 3.6
    utf8 = len(wire.encode("utf-8", errors="replace"))
    return max(
        estimate_prompt_tokens(messages),
        math.ceil(utf8 / density),
        # Punctuation and numeric fragments can cost a full token each.
        sum(wire.count(c) for c in '{}[]":,') + len(wire.split()),
    )


@dataclass(frozen=True)
class PromptBudget:
    # target drives compression. hard is an optional known admission ceiling.
    target: int
    hard: int | None
    schema: int
    window: int | None


def plan(model, output, tools=(), *, remaining=None, window=None):
    """Reserve output and schema once, separately from rolling throughput."""
    if not window:
        try:
            window = ModelRegistry.get(model).context_length or None
        except (KeyError, AttributeError):
            pass
    if model.startswith(PUBLIC_PREFIXES):
        from friday.engine.public_chat import CONTEXTS
        from friday.engine.vaaya import CONTEXTS as VAAYA_CONTEXTS

        ceiling = CONTEXTS.get(model) or VAAYA_CONTEXTS.get(model)
        if ceiling:
            window = min(window or ceiling, ceiling)
    schema = count(model, [], tools) - count(model, []) if tools else 0
    ceilings = [n for n in (window, remaining) if n is not None]
    hard = max(0, min(ceilings) - output - schema) if ceilings else None
    # A soft input target controls spend even on a very large context window.
    # Keep the previous target for unrecognized engines without a known limit.
    if ceilings or model.startswith(
        ("groq/", "cloudflare/", "nvidia/", *PUBLIC_PREFIXES)
    ):
        target = min(6144, max(0, 8192 - output - schema - 512))
    else:
        target = min(3000, max(2048, 4096 - schema))
    if hard is not None:
        target = min(target, max(0, hard - min(512, hard // 8)))
    return PromptBudget(target, hard, schema, window)


# Bind only around native Chat, never forward Python callbacks to adapters.
# Both streaming and JSON native Chat run this same tool loop.
_planner = ContextVar("native_chat_planner", default=None)


@contextmanager
def route_planner(callback):
    token = _planner.set(callback)
    try:
        yield
    finally:
        _planner.reset(token)


def route_view(messages, model, engine, output, options):
    planner = _planner.get()
    if planner is None:
        return messages
    return planner(messages, model, engine, output, options)


def candidate_plan(model, engine, output, options):
    """Read current per-model, shared and provider-reported headroom."""
    from friday.engine.cloudflare import CloudflareEngine, reservation_cost
    from friday.engine.cloudflare_models import CHAT_MODELS

    tools = options.get("tools", ())
    quotas = getattr(meter.current(), "quotas", None)
    provider = model.partition("/")[0]
    if getattr(engine, "engine_id", None) == "nim":
        provider = "nvidia"
    remaining = window = None
    if isinstance(quotas, Quotas):
        shared, specific = quotas.rules(provider, model)
        window = specific.get("context_window") or shared.get("context_window")
        if (shared or specific) and provider in ("groq", "nvidia", *PUBLIC_PROVIDERS):
            remaining = quotas.token_headroom(provider, model)
    if isinstance(engine, CloudflareEngine) and engine._budget and model in CHAT_MODELS:
        # Estimate the portion left for message bytes after output, framing
        # and tool schemas. The exact padded cost is reserved by the adapter.
        empty = engine.build_payload([], model, 0.7, output, False, options)
        spare = engine._budget.remaining() - reservation_cost(empty)
        rate = CHAT_MODELS[model].input_rate
        budget = plan(model, output, tools, window=window)
        return PromptBudget(
            min(budget.target, max(0, spare // (4 * rate))),
            budget.hard,
            budget.schema,
            budget.window,
        )
    return plan(model, output, tools, remaining=remaining, window=window)
