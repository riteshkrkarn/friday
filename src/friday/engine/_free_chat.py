"""Shared OpenAI-compatible transport for the two budgeted free gateways."""

from __future__ import annotations

import json
from contextlib import aclosing

import httpx

from friday.core import ai_metering as meter
from friday.engine._base import EngineConnectionError, InferenceEngine
from friday.engine._stubs import StreamChunk
from friday.engine.cancellation import raise_if_inference_cancelled


class FreeChatEngine(InferenceEngine):
    """Adapters supply fixed URLs, allowlisted payloads and quota admission."""

    is_cloud = True

    @property
    def _ai_meter(self):
        return meter.current()

    def _settle(self, hold, usage):
        """Optional additional budget outside of the shared token ledger."""

    def _client_options(self):
        return dict(
            headers={"Authorization": "Bearer " + self._token},
            timeout=httpx.Timeout(75, connect=10),
            trust_env=False,
            follow_redirects=False,
        )

    def _check(self, response):
        if not response.is_success:
            error = EngineConnectionError(
                f"{self.display_name} returned HTTP {response.status_code}"
            )
            error.status_code = response.status_code
            raise error

    @meter.owned_run
    def generate(self, messages, *, model, temperature=0.7, max_tokens=1024, **kwargs):
        payload, hold = self._prepare(
            messages, model, temperature, max_tokens, False, kwargs
        )
        with httpx.Client(**self._client_options()) as client:
            raise_if_inference_cancelled()
            response = meter.post(
                self.engine_id,
                model.removeprefix(self.engine_id + "/"),
                client.post,
                self._url,
                json=payload,
            )
            self._check(response)
            data = response.json()
        usage = data.get("usage") or {}
        self._settle(hold, usage)
        if not data.get("choices"):
            raise EngineConnectionError(f"{self.display_name} returned no completion")
        choice = data["choices"][0]
        msg = choice["message"]
        result = dict(
            content=msg.get("content") or "",
            usage=usage,
            model=model,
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
                self.engine_id,
                model.removeprefix(self.engine_id + "/"),
                client,
                "POST",
                self._url,
                json=payload,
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
                        raise EngineConnectionError(
                            f"{self.display_name} stream failed"
                        )
                    # Some Workers AI models send digits as JSON numbers.
                    # Normalize before the first-token check so zero survives.
                    choices = packet.get("choices") or []
                    for choice in choices:
                        delta = choice.get("delta") or {}
                        value = delta.get("content")
                        if type(value) in (int, float):
                            delta["content"] = str(value)
                        elif value is not None and not isinstance(value, str):
                            raise EngineConnectionError(
                                f"Invalid {self.display_name} text delta"
                            )
                    attempt.observe(packet)
                    usage = packet.get("usage") or usage
                    for choice in choices:
                        delta = choice.get("delta") or {}
                        finish = choice.get("finish_reason") or finish
                        if delta.get("content") or delta.get("tool_calls"):
                            yield StreamChunk(
                                content=delta.get("content"),
                                tool_calls=delta.get("tool_calls"),
                            )
        if not finish:
            raise EngineConnectionError(
                f"{self.display_name} stream ended without a finish reason"
            )
        self._settle(hold, usage)
        yield StreamChunk(finish_reason=finish, usage=usage)
