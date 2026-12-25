"""Allowlisted OpenAI-compatible gateways for standalone public Chat."""

from __future__ import annotations

import os

from friday.core import ai_metering as meter
from friday.core.registry import EngineRegistry
from friday.engine._base import EngineConnectionError
from friday.engine._free_chat import FreeChatEngine
from friday.engine.credit_budget import SARVAM_RATES, enabled, rates_current
from friday.engine.quotas import Quotas
from friday.engine.vaaya_privacy import public_payload

NABH = "nabh/gpt-oss-20b"
FLASH = "freemodel/deepseek-v4.1-flash-1017"
GLM = "freemodel/glm-5.3-flash"
LUNA = "freemodel/gpt-6-luna"
# Retain the catalogue ID for the dashboard, never dispatch during maintenance.
MAINTENANCE = frozenset({LUNA})
CONTEXTS = {
    NABH: 131072,
    FLASH: 128000,
    GLM: 128000,
    "freemodel/claude-haiku-5.5": 128000,
    "freemodel/gpt-6.2-astra": 128000,
    "freemodel/grok-4.7": 128000,
    LUNA: 128000,
    "sarvam/sarvam-105b": 131072,
    "sarvam/deepseekv4.1-flash-1214": 1000000,
    "sarvam/qwen38-27b": 262144,
}
ACTIVE_MODELS = frozenset(CONTEXTS) - MAINTENANCE


class PublicChatEngine(FreeChatEngine):
    """Only advertise a public route with a key and a persistent budget."""

    effort_models = ()
    models = ()

    def __init__(self, *, quota_db=None, limits=None):
        from friday.telemetry.ai_usage import UsageMonitor

        self._token = os.getenv(self.engine_id.upper() + "_API_KEY", "").strip()
        self._local = UsageMonitor(None)
        rule = (limits or {}).get(self.engine_id, {})
        if self._token and quota_db and enabled(self.engine_id, rule):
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
        return (
            model in self.models
            and self.health()
            and rates_current(model, self._local.quotas.clock())
        )

    def list_models(self):
        return [model for model in self.models if self.can_serve(model)]

    def _prepare(self, messages, model, temperature, max_tokens, stream, options):
        if not self.can_serve(model):
            raise EngineConnectionError(f"{self.display_name} model unavailable")
        if type(max_tokens) is not int or not 1 <= max_tokens <= 16384:
            raise ValueError(f"{self.display_name} requires 1 to 16384 output tokens")
        rows, web = public_payload(messages)

        # Never forward caller-controlled routing, headers, model aliases,
        # additional completions or a second output-token budget.
        payload = dict(
            model=model.removeprefix(self.engine_id + "/"),
            messages=rows,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
        )
        if type(options.get("top_p")) in (int, float):
            payload["top_p"] = options["top_p"]
        if model in self.effort_models and options.get("reasoning_effort") in (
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


@EngineRegistry.register("nabh")
class NabhEngine(PublicChatEngine):
    engine_id = "nabh"
    display_name = "Nabh"
    _url = "https://api.nabh.cloud/v1/chat/completions"
    models = (NABH,)


@EngineRegistry.register("freemodel")
class FreeModelEngine(PublicChatEngine):
    engine_id = "freemodel"
    display_name = "FreeModel"
    _url = "https://freemodel.in/v1/chat/completions"
    models = tuple(
        m for m in CONTEXTS if m.startswith("freemodel/") and m not in MAINTENANCE
    )


@EngineRegistry.register("sarvam")
class SarvamEngine(PublicChatEngine):
    engine_id = "sarvam"
    display_name = "Sarvam"
    _url = "https://api.sarvam.ai/v2/chat/completions"
    models = tuple(SARVAM_RATES)
