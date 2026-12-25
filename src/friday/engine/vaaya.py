"""Vaaya chat completions, restricted to the reviewed free model IDs."""

from __future__ import annotations

import os

from friday.core import ai_metering as meter
from friday.core.registry import EngineRegistry
from friday.engine._base import EngineConnectionError
from friday.engine._free_chat import FreeChatEngine
from friday.engine.quotas import Quotas
from friday.engine.vaaya_privacy import public_payload

PRIMARY = "vaaya/openai/gpt-oss-120b:free"
SMALL = "vaaya/openai/gpt-oss-20b:free"
DEEPSEEK = "vaaya/deepseek/deepseek-v4.1-flash:free"
GEMMA = "vaaya/google/gemma-4-26b-a4b-it:free"
CONTEXTS = {PRIMARY: 131072, DEEPSEEK: 1000000, GEMMA: 262144, SMALL: 131072}
CHAT_MODELS = tuple(CONTEXTS)
NATIVE_TOOL_MODELS = frozenset(CHAT_MODELS)


@EngineRegistry.register("vaaya")
class VaayaEngine(FreeChatEngine):
    """Only advertise the gateway with a key and a persistent, shared budget."""

    engine_id = "vaaya"
    display_name = "Vaaya"
    _url = "https://vaaya.ai/api/llm/v1/chat/completions"

    def __init__(self, *, quota_db=None, limits=None):
        from friday.telemetry.ai_usage import UsageMonitor

        self._token = os.getenv("VAAYA_API_KEY", "").strip()
        self._local = UsageMonitor(None)
        rule = (limits or {}).get("vaaya", {})
        if self._token and quota_db and rule.get("tpd") and rule.get("rpm"):
            self._local.quotas = Quotas(quota_db, limits)

    @property
    def _ai_meter(self):
        # Direct engine calls must also use the configured ledger. Reuse the
        # server's monitor when bound so usage is recorded exactly once.
        sink = meter.current()
        quotas = getattr(sink, "quotas", None)
        local = self._local.quotas
        if (
            local
            and isinstance(quotas, Quotas)
            and quotas.path == local.path
            and quotas.limits == local.limits
        ):
            return sink
        return self._local

    def health(self):
        return self._local.quotas is not None

    def can_serve(self, model):
        return model in CHAT_MODELS and self.health()

    def list_models(self):
        return list(CHAT_MODELS) if self.health() else []

    def _prepare(self, messages, model, temperature, max_tokens, stream, options):
        if not self.can_serve(model):
            raise EngineConnectionError("Vaaya free model unavailable")
        if type(max_tokens) is not int or not 1 <= max_tokens <= 16384:
            raise ValueError("Vaaya requires 1 to 16384 output tokens")
        rows, web = public_payload(messages)

        # Never forward caller-controlled routing, headers, model aliases,
        # additional completions or a second output-token budget.
        payload = dict(
            model=model.removeprefix("vaaya/"),
            messages=rows,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
        )
        if type(options.get("top_p")) in (int, float):
            payload["top_p"] = options["top_p"]
        if model in (PRIMARY, SMALL) and options.get("reasoning_effort") in (
            "low",
            "medium",
            "high",
        ):
            payload["reasoning_effort"] = options["reasoning_effort"]
        if web and options.get("tools") and options.get("tool_choice") != "none":
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": "web_search",
                        "description": "Search the public web with a text query.",
                        "parameters": {
                            "type": "object",
                            "properties": {"query": {"type": "string"}},
                            "required": ["query"],
                        },
                    },
                }
            ]
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload, None
