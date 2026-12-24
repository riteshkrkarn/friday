"""Workers AI GPT-OSS, with admission control independent of optional telemetry."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import time
from contextlib import aclosing

import httpx

from friday.core import ai_metering as meter
from friday.core.registry import EngineRegistry
from friday.engine._base import (
    EngineConnectionError,
    InferenceEngine,
    messages_to_dicts,
)
from friday.engine._stubs import StreamChunk
from friday.engine.cancellation import raise_if_inference_cancelled
from friday.engine.quotas import Limited, Quotas

logger = logging.getLogger(__name__)
MODEL_ID = "openai/gpt-oss-120b"
MODEL = "cloudflare/" + MODEL_ID
WIRE_MODEL = "@cf/" + MODEL_ID
DAILY_LIMIT = 8_000
_MICRO = 1_000_000
_DAY = 86_400


class NeuronBudget:
    """Reserve before sending, including all output tokens. Unknown costs stay held."""

    def __init__(self, path, account, limit=DAILY_LIMIT, clock=time.time):
        if type(limit) is not int or not 0 <= limit <= DAILY_LIMIT:
            raise ValueError("Cloudflare neurons_per_day must be between 0 and 8000")
        self.db = Quotas(path, {}, clock)
        self.account = hashlib.sha256(account.encode()).hexdigest()
        self.limit = limit * _MICRO

    def reserve(self, payload):
        # UTF-8 bytes bound text tokens, including serialized tool definitions.
        # Pad for the hidden chat template and tool-call framing. GPT-OSS rates:
        # https://developers.cloudflare.com/workers-ai/platform/pricing/
        size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        size += (
            512 + 32 * len(payload["messages"]) + 128 * len(payload.get("tools", []))
        )
        maximum = size * 31_818 + payload["max_tokens"] * 68_182
        raise_if_inference_cancelled()
        if maximum > self.limit:
            raise Limited(None)
        with self.db.transaction() as db:
            now = self.db.clock()
            day = int(now // _DAY)
            db.execute("""CREATE TABLE IF NOT EXISTS cloudflare_neurons(
                account TEXT NOT NULL, day INTEGER NOT NULL, used INTEGER NOT NULL,
                PRIMARY KEY (account, day))""")
            db.execute("DELETE FROM cloudflare_neurons WHERE day < ?", (day - 1,))
            db.execute(
                "INSERT OR IGNORE INTO cloudflare_neurons VALUES(?,?,0)",
                (self.account, day),
            )
            change = db.execute(
                "UPDATE cloudflare_neurons SET used=used+? "
                "WHERE account=? AND day=? AND used+?<=?",
                (maximum, self.account, day, maximum, self.limit),
            )
            if not change.rowcount:
                raise Limited((day + 1) * _DAY - now)
        return day, maximum

    def settle(self, reservation, usage):
        day, held = reservation
        neurons = usage.get("neurons") if isinstance(usage, dict) else None
        if type(neurons) not in (float, int) or not 0 < neurons <= 1_000_000:
            return  # Never release capacity on missing or invalid usage.
        actual = math.ceil(neurons * _MICRO)
        try:
            with self.db.transaction() as db:
                db.execute(
                    "UPDATE cloudflare_neurons SET used=used+? "
                    "WHERE account=? AND day=?",
                    (actual - held, self.account, day),
                )
        except (OSError, sqlite3.Error):
            logger.warning("Cloudflare metering unavailable, retaining the reservation")


@EngineRegistry.register("cloudflare")
class CloudflareEngine(InferenceEngine):
    """Only the configured text model is allowed through this metered endpoint."""

    engine_id = "cloudflare"
    is_cloud = True

    def __init__(self, *, quota_db=None, neurons_per_day=0):
        account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
        self._token = (
            os.getenv("CLOUDFLARE_API_TOKEN") or os.getenv("CLOUDFLAREAI_API_KEY") or ""
        ).strip()
        self._budget = None
        if (
            quota_db
            and neurons_per_day
            and self._token
            and re.fullmatch(r"[a-fA-F0-9]{32}", account)
        ):
            account = account.lower()
            self._budget = NeuronBudget(quota_db, account, neurons_per_day)
            self._url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"

    def health(self):
        return self._budget is not None

    def can_serve(self, model):
        return model == MODEL and self.health()

    def list_models(self):
        return [MODEL] if self.health() else []

    def _prepare(self, messages, model, temperature, max_tokens, stream, options):
        if not self.can_serve(model):
            raise EngineConnectionError("Cloudflare Workers AI is unavailable")
        if type(max_tokens) is not int or max_tokens <= 0:
            raise ValueError("Cloudflare requires a positive output limit")
        rows = messages_to_dicts(messages)
        for row in rows:
            if row.get("images") or not isinstance(row.get("content") or "", str):
                raise ValueError("Cloudflare GPT-OSS accepts text only")
            if row["content"] is None:
                row["content"] = ""
        # Allowlist inference options. Never forward SDK headers, an alternate
        # model, multiple completions or another token limit around the budget.
        payload = dict(
            model=WIRE_MODEL,
            messages=rows,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=stream,
        )
        for key in ("reasoning_effort", "top_p", "stop", "response_format", "seed"):
            if options.get(key) is not None:
                payload[key] = options[key]
        if options.get("tools") and options.get("tool_choice") != "none":
            payload["tools"] = options["tools"]
            if options.get("tool_choice") is not None:
                payload["tool_choice"] = options["tool_choice"]
        if stream:
            payload["stream_options"] = {"include_usage": True}
        try:
            reservation = self._budget.reserve(payload)
        except (sqlite3.Error, OSError):
            raise EngineConnectionError("Cloudflare budget unavailable") from None
        return payload, reservation

    def _client_options(self):
        return dict(
            headers={"Authorization": "Bearer " + self._token},
            timeout=httpx.Timeout(75, connect=10),
            trust_env=False,
            follow_redirects=False,
        )

    @staticmethod
    def _check(response):
        if not response.is_success:
            error = EngineConnectionError(
                f"Cloudflare returned HTTP {response.status_code}"
            )
            error.status_code = response.status_code
            raise error

    @meter.scope()
    def generate(self, messages, *, model, temperature=0.7, max_tokens=1024, **kwargs):
        payload, hold = self._prepare(
            messages, model, temperature, max_tokens, False, kwargs
        )
        with httpx.Client(**self._client_options()) as client:
            raise_if_inference_cancelled()
            response = meter.post(
                "cloudflare", MODEL_ID, client.post, self._url, json=payload
            )
            self._check(response)
            data = response.json()
        usage = data.get("usage") or {}
        self._budget.settle(hold, usage)
        if not data.get("choices"):
            raise EngineConnectionError("Cloudflare returned no completion")
        choice = data["choices"][0]
        msg = choice["message"]
        result = dict(
            content=msg.get("content") or "",
            usage=usage,
            model=MODEL,
            finish_reason=choice.get("finish_reason") or "stop",
            cost_usd=0.0,
        )
        if msg.get("tool_calls"):
            result["tool_calls"] = [
                {
                    "id": call["id"],
                    "name": call["function"]["name"],
                    "arguments": call["function"]["arguments"],
                }
                for call in msg["tool_calls"]
            ]
        return result

    async def stream(self, messages, *, model, **kwargs):
        async with aclosing(
            self.stream_full(messages, model=model, **kwargs)
        ) as chunks:
            async for chunk in chunks:
                if chunk.content:
                    yield chunk.content

    @meter.stream_run
    async def stream_full(
        self, messages, *, model, temperature=0.7, max_tokens=1024, **kwargs
    ):
        payload, hold = self._prepare(
            messages, model, temperature, max_tokens, True, kwargs
        )
        usage = None
        finish = None
        async with httpx.AsyncClient(**self._client_options()) as client:
            raise_if_inference_cancelled()
            async with meter.http_stream(
                "cloudflare", MODEL_ID, client, "POST", self._url, json=payload
            ) as (response, attempt):
                self._check(response)
                async for line in response.aiter_lines():
                    raise_if_inference_cancelled()
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    packet = json.loads(raw)
                    if packet.get("error") or packet.get("errors"):
                        raise EngineConnectionError("Cloudflare stream failed")
                    attempt.observe(packet)
                    usage = packet.get("usage") or usage
                    for choice in packet.get("choices") or []:
                        delta = choice.get("delta") or {}
                        finish = choice.get("finish_reason") or finish
                        if delta.get("content") or delta.get("tool_calls"):
                            yield StreamChunk(
                                content=delta.get("content"),
                                tool_calls=delta.get("tool_calls"),
                            )
        if not finish:
            raise EngineConnectionError(
                "Cloudflare stream ended without a finish reason"
            )
        self._budget.settle(hold, usage)
        yield StreamChunk(finish_reason=finish, usage=usage)
