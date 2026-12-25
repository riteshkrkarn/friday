# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""NVIDIA NIM inference engine — self-hosted inference microservices."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any, Dict, List

import httpx

from friday.core import ai_metering as meter
from friday.core._network import endpoint_is_local_network
from friday.core.registry import EngineRegistry
from friday.core.types import Message
from friday.engine._base import (
    EngineConnectionError,
    InferenceEngine,
    estimate_prompt_tokens,
    messages_to_dicts,
)
from friday.engine._stubs import StreamChunk

logger = logging.getLogger(__name__)


def _model_unavailable(response: httpx.Response) -> bool:
    """NIM reports degraded deployments as 400, alongside genuine request errors."""
    if response.status_code in (410, 502, 503, 504):
        return True
    if response.status_code != 400:
        return False
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError, httpx.ResponseNotRead):
        return False
    return isinstance(detail, str) and bool(re.fullmatch(
        r"Function id '[0-9a-fA-F-]{36}': DEGRADED function cannot be invoked", detail.strip(),
    ))


async def _check_stream_response(response: httpx.Response) -> None:
    if response.status_code == 400:
        # Read the error before the streaming context closes the connection.
        await response.aread()
    response.raise_for_status()


def _host_is_local(host: str) -> bool:
    """Return True when *host* points at this machine or the local network."""
    return endpoint_is_local_network(host)


def _tool_arguments(function: dict, tools: list) -> Any:
    """Canonicalize absent inputs only when the offered function accepts none."""
    raw = function.get("arguments", "{}")
    if raw is not None and not (
        isinstance(raw, str) and raw.strip() in {"", "null", '"{}"'}
    ):
        return raw
    for tool in tools:
        spec = tool.get("function") or {}
        if tool.get("type") != "function" or spec.get("name") != function.get("name"):
            continue
        schema = spec.get("parameters") or {}
        if (
            schema.get("type") == "object"
            and schema.get("properties") == {}
            and schema.get("additionalProperties") is False
            and not schema.get("required")
        ):
            return "{}"
    return raw


@EngineRegistry.register("nim")
class NIMEngine(InferenceEngine):
    """NVIDIA NIM inference engine.

    Supports local and remote NIM deployments with OpenAI-compatible API.
    Requires NIM_API_KEY for NVIDIA-hosted NIM endpoints, optional for self-hosted.
    """

    engine_id = "nim"
    _default_host = "https://integrate.api.nvidia.com"
    _api_prefix = "/v1"
    # Conservative class-level default: an unconfigured NIM talks to NVIDIA's
    # hosted endpoint. Engine fallback uses this flag to prefer the same
    # boundary, and without it a healthy local Ollama lost
    # to a remote API whenever the preferred engine was unavailable. The
    # instance value below reflects the host actually in use, so a self-hosted
    # NIM is still recognised as local.
    is_cloud = True

    def __init__(self, host: str | None = None, *, timeout: float = 90.0) -> None:
        env_host = os.environ.get("NIM_HOST")
        self._host = (host or env_host or self._default_host).rstrip("/")
        self.is_cloud = not _host_is_local(self._host)

        api_key = os.environ.get("NIM_API_KEY", "")
        self._api_key = api_key if api_key else None

        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        self._timeout = timeout
        self._client = httpx.Client(
            base_url=self._host,
            timeout=timeout,
            headers=headers,
        )

    def _get_headers(self) -> Dict[str, str]:
        """Get headers for requests, including auth if configured."""
        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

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
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages_to_dicts(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
            **kwargs,
        }
        if "tools" in payload and "tool_choice" not in payload:
            payload["tool_choice"] = "auto"
        t0 = time.time()
        logger.info("[NIM] Calling POST %s/chat/completions model=%s (messages=%d, tools=%s, max_tokens=%d)",
                    self._host, model, len(messages), "tools" in payload, max_tokens)
        try:
            url = f"{self._api_prefix}/chat/completions"
            resp = meter.post(
                "nvidia",
                model,
                self._client.post,
                url,
                json=payload,
                headers=self._get_headers(),
                timeout=(
                    min(self._timeout, _verification_timeout)
                    if _verification_timeout is not None else self._timeout
                ),
            )
            elapsed = time.time() - t0
            resp.raise_for_status()
            logger.info("[NIM] Response %d OK for model=%s in %.2fs", resp.status_code, model, elapsed)
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            elapsed = time.time() - t0
            logger.error("[NIM] Connection/Timeout error for model=%s after %.2fs: %s", model, elapsed, exc)
            raise EngineConnectionError(
                f"NIM engine not reachable at {self._host}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            elapsed = time.time() - t0
            logger.error("[NIM] HTTP error %s for model=%s after %.2fs", exc.response.status_code, model, elapsed)
            if _model_unavailable(exc.response):
                raise EngineConnectionError(
                    f"NIM engine at {self._host} returned {exc.response.status_code}"
                ) from exc
            raise
        data = resp.json()
        choices = data.get("choices", [])
        if not choices:
            return {
                "content": "",
                "usage": data.get("usage", {}),
                "model": data.get("model", model),
                "finish_reason": "error",
            }
        choice = choices[0]
        usage = data.get("usage", {})
        reported_prompt = usage.get("prompt_tokens", 0)
        estimated_prompt = estimate_prompt_tokens(messages)
        prompt_tokens = max(reported_prompt, estimated_prompt)
        completion_tokens = usage.get("completion_tokens", 0)
        msg = choice.get("message", {})
        content = msg.get("content") or ""
        if not content and _verification_timeout is None:
            content = msg.get("reasoning_content") or ""
        result: Dict[str, Any] = {
            "content": content,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "prompt_tokens_evaluated": reported_prompt or prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            "model": data.get("model", model),
            "finish_reason": choice.get("finish_reason", "stop"),
        }
        raw_tool_calls = choice["message"].get("tool_calls", [])
        if raw_tool_calls:
            result["tool_calls"] = [
                {
                    "id": tc.get("id", ""),
                    "name": tc.get("function", {}).get("name", ""),
                    "arguments": _tool_arguments(
                        tc.get("function", {}), payload.get("tools") or []
                    ),
                }
                for tc in raw_tool_calls
            ]
        return result

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages_to_dicts(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            **kwargs,
        }
        if payload.get("stream") and meter.current() is not None:
            payload.setdefault("stream_options", {"include_usage": True})
        if "tools" in payload and "tool_choice" not in payload:
            payload["tool_choice"] = "auto"
        t0 = time.time()
        logger.info("[NIM] Starting stream POST %s/chat/completions model=%s (messages=%d, max_tokens=%d)",
                    self._host, model, len(messages), max_tokens)
        try:
            url = f"{self._api_prefix}/chat/completions"
            async with httpx.AsyncClient(
                base_url=self._host,
                timeout=self._timeout,
                headers=self._get_headers(),
            ) as client:
                async with meter.http_stream(
                    "nvidia", model, client, "POST", url, json=payload
                ) as (resp, attempt):
                    await _check_stream_response(resp)
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data_str = line[len("data:") :].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                            attempt.observe(chunk)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices", [])
                        if not choices:
                            continue
                        delta = choices[0].get("delta", {})
                        content = delta.get("content") or delta.get("reasoning_content")
                        if content:
                            yield content
            logger.info("[NIM] Stream completed for model=%s in %.2fs", model, time.time() - t0)
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            logger.error("[NIM] Stream connection/timeout error for model=%s after %.2fs: %s", model, time.time() - t0, exc)
            raise EngineConnectionError(
                f"NIM engine not reachable at {self._host}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            logger.error("[NIM] Stream HTTP error %s for model=%s after %.2fs", exc.response.status_code, model, time.time() - t0)
            if _model_unavailable(exc.response):
                raise EngineConnectionError(
                    f"NIM engine at {self._host} returned {exc.response.status_code}"
                ) from exc
            raise

    async def stream_full(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        **kwargs: Any,
    ) -> AsyncIterator["StreamChunk"]:
        """Yield StreamChunks with content, tool_calls, and finish_reason."""
        msg_dicts = messages_to_dicts(messages)
        payload: Dict[str, Any] = {
            "model": model,
            "messages": msg_dicts,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            **kwargs,
        }
        if payload.get("stream") and meter.current() is not None:
            payload.setdefault("stream_options", {"include_usage": True})
        if "tools" in payload and "tool_choice" not in payload:
            payload["tool_choice"] = "auto"
        t0 = time.time()
        logger.info("[NIM] Starting stream_full POST %s/chat/completions model=%s (tools=%s, max_tokens=%d)",
                    self._host, model, "tools" in payload, max_tokens)
        try:
            url = f"{self._api_prefix}/chat/completions"
            async with httpx.AsyncClient(
                base_url=self._host,
                timeout=self._timeout,
                headers=self._get_headers(),
            ) as client:
                async with meter.http_stream(
                    "nvidia", model, client, "POST", url, json=payload
                ) as (resp, attempt):
                    await _check_stream_response(resp)
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data_str = line[len("data:") :].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                            attempt.observe(chunk)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices", [])
                        if not choices:
                            continue
                        choice = choices[0]
                        delta = choice.get("delta", {})
                        finish = choice.get("finish_reason")
                        content = delta.get("content") or delta.get("reasoning_content")
                        tool_calls = delta.get("tool_calls")
                        usage = chunk.get("usage")

                        if content or tool_calls or finish or usage:
                            yield StreamChunk(
                                content=content,
                                tool_calls=tool_calls,
                                finish_reason=finish,
                                usage=usage,
                            )
            logger.info("[NIM] stream_full completed for model=%s in %.2fs", model, time.time() - t0)
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            logger.error("[NIM] stream_full connection/timeout error for model=%s after %.2fs: %s", model, time.time() - t0, exc)
            raise EngineConnectionError(
                f"NIM engine not reachable at {self._host}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            logger.error("[NIM] stream_full HTTP error %s for model=%s after %.2fs", exc.response.status_code, model, time.time() - t0)
            if _model_unavailable(exc.response):
                raise EngineConnectionError(
                    f"NIM engine at {self._host} returned {exc.response.status_code}"
                ) from exc
            raise

    def list_models(self) -> List[str]:
        try:
            resp = self._client.get(
                f"{self._api_prefix}/models",
                headers=self._get_headers(),
            )
            resp.raise_for_status()
        except (
            httpx.ConnectError,
            httpx.TimeoutException,
            httpx.HTTPStatusError,
        ) as exc:
            logger.warning("Failed to list models from NIM at %s: %s", self._host, exc)
            return []
        data = resp.json()
        return [m["id"] for m in data.get("data", [])]

    def health(self) -> bool:
        try:
            resp = self._client.get(
                f"{self._api_prefix}/health/ready",
                timeout=2.0,
                headers=self._get_headers(),
            )
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        try:
            resp = self._client.get(
                f"{self._api_prefix}/models",
                timeout=2.0,
                headers=self._get_headers(),
            )
            return resp.status_code == 200
        except Exception as exc:
            logger.debug("NIM health check failed at %s: %s", self._host, exc)
            return False

    def close(self) -> None:
        self._client.close()

    def __repr__(self) -> str:
        return f"NIMEngine(host={self._host})"
