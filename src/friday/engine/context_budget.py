"""Offline planning for one native Chat generation. Never reserve or send here."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

from friday.core.registry import ModelRegistry
from friday.engine._base import estimate_prompt_tokens, messages_to_dicts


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


def plan(model, output, tools=(), *, remaining=None, window=None):
    """Reserve output and schema once, separately from rolling throughput."""
    if window is None:
        try:
            window = ModelRegistry.get(model).context_length or None
        except (KeyError, AttributeError):
            pass
    schema = count(model, [], tools) - count(model, []) if tools else 0
    ceilings = [n for n in (window, remaining) if n is not None]
    hard = max(0, min(ceilings) - output - schema) if ceilings else None
    # A soft input target controls spend even on a very large context window.
    # Keep the previous target for unrecognized engines without a known limit.
    if model.startswith(("groq/", "cloudflare/", "nvidia/")) or ceilings:
        target = min(6144, max(0, 8192 - output - schema - 512))
    else:
        target = min(3000, max(2048, 4096 - schema))
    if hard is not None:
        target = min(target, max(0, hard - min(512, hard // 8)))
    return PromptBudget(target, hard, schema)
