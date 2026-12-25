"""AI-only usage accounting. Observation never initiates or retries inference."""

from __future__ import annotations

import atexit
import json
import logging
import math
import os
import re
import threading
import time
from contextlib import ExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar
from functools import wraps
from uuid import uuid4

from friday.core import chat_latency

_log = logging.getLogger(__name__)
_guard = threading.RLock()
_monitors = {}
_inherit = object()
_sink = ContextVar("ai_sink", default=_inherit)
_run = ContextVar("ai_run", default=None)
_role = ContextVar("ai_role", default="friday")
_step = ContextVar("ai_step", default=None)
_tool = ContextVar("ai_tool", default=None)
_kind = ContextVar("ai_attempt_kind", default="initial")
_prompt_sizes = ContextVar("native_chat_prompt_sizes", default=None)


@contextmanager
def measuring_prompts():
    token = _prompt_sizes.set(None)
    try:
        yield
    finally:
        _prompt_sizes.reset(token)


def prompt_sizes(before: int, after: int, recoveries: int):
    _prompt_sizes.set((before, after, recoveries))


_foreground = ContextVar("interactive_chat", default=False)
_background: ContextVar[str | None] = ContextVar("background_inference", default=None)


@contextmanager
def background(task: str = "routine"):
    """Scope a task to this worker, without passing routing options to providers."""
    token = _background.set(task)
    try:
        yield
    finally:
        _background.reset(token)


def is_background() -> bool:
    return _background.get() is not None


def background_task() -> str | None:
    return _background.get()


@contextmanager
def attempt_kind(kind):
    """Mark recovery attempts without counting ordinary tool steps as retries."""
    token = _kind.set(kind or _kind.get())
    try:
        yield
    finally:
        _kind.reset(token)


async def routed_stream(iterator, index):
    """Keep the route marker inside the provider iterator."""
    try:
        while True:
            with attempt_kind("fallback" if index else None):
                try:
                    chunk = await anext(iterator)
                except StopAsyncIteration:
                    return
            yield chunk
    finally:
        close = getattr(iterator, "aclose", None)
        if close:
            await close()


def current():
    sink = _sink.get()
    if sink is not _inherit:
        return sink
    # An unbound worker may inherit only an unambiguous runtime.
    with _guard:
        return next(iter(_monitors.values()))[0] if len(_monitors) == 1 else None


def acquire_default():
    from friday.core.config import load_config

    try:
        return acquire(load_config())
    except Exception:
        _log.warning("Unable to read AI usage settings")
        return None


def _export_settings(config):
    """Keep an explicit project opt-in and its credential together."""
    cfg = getattr(config, "metricai", None)
    env_file = getattr(cfg, "env_file", "")
    if isinstance(env_file, str) and env_file:
        try:
            values = {}
            path = config._config_dir / env_file
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                name, sep, value = line.partition("=")
                name = name.strip()
                if sep and name in {"FRIDAY_METRICAI_ENABLED", "METRICAI_API_KEY"}:
                    values[name] = value.strip().strip("'\"").strip()
            if "FRIDAY_METRICAI_ENABLED" in values:
                enabled = values["FRIDAY_METRICAI_ENABLED"].lower() == "true"
                return enabled, values.get("METRICAI_API_KEY", "") if enabled else ""
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            _log.warning("Cannot read the configured MetricAI environment file")
            return False, ""
    enabled = getattr(cfg, "enabled", False) is True
    return enabled, os.environ.get("METRICAI_API_KEY", "").strip() if enabled else ""


def acquire(config):
    """Share the exporter across CLI, server and worker threads in one process."""
    from friday.telemetry.ai_usage import UsageMonitor

    telemetry = getattr(config, "telemetry", None)
    local = (
        getattr(telemetry, "enabled", False) is True
        and getattr(telemetry, "ai_usage", True) is True
    )
    path = getattr(telemetry, "db_path", None) if local else None
    cfg = getattr(config, "metricai", None)
    export, key = _export_settings(config)
    intelligence = getattr(config, "intelligence", None)
    limits = getattr(intelligence, "provider_limits", None)
    if not isinstance(limits, dict):
        limits = None
    if not path and not key and not limits:
        return None
    quota_path = intelligence.quota_db if limits else None
    identity = (path, cfg.db_path if export else None, key, quota_path, repr(limits))
    with _guard:
        if identity in _monitors:
            _monitors[identity][1] += 1
            return _monitors[identity][0]
        box = None
        if key:
            try:
                from friday.telemetry.metricai_export import Outbox

                box = Outbox(cfg.db_path, key)
                box.start()
            except Exception:
                box = None
                _log.warning("MetricAI outbox unavailable")
        if not path and not box and not limits:
            return None
        monitor = UsageMonitor(path, box, "unavailable" if export and not box else "")
        if limits:
            from friday.engine.quotas import Quotas

            monitor.quotas = Quotas(quota_path, limits)
        _monitors[identity] = [monitor, 1]
        return monitor


def release(sink):
    with _guard:
        identity = next((k for k, (s, _) in _monitors.items() if s is sink), None)
        if identity is None:
            return
        _monitors[identity][1] -= 1
        if _monitors[identity][1]:
            return
        del _monitors[identity]
    sink.close()


@atexit.register
def _shutdown():
    with _guard:
        for sink, _ in _monitors.values():
            sink.close()
        _monitors.clear()


def _label(value, fallback="unknown"):
    if isinstance(value, str) and re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,119}", value
    ):
        if "://" not in value and not re.search(
            r"(?:^|/)(?:sk-|nvapi-|metricai_|gsk_|AIza)", value, re.I
        ):
            return value
    return fallback


class _Run:
    """Close only after the last provider finishes, even after caller cancellation."""

    def __init__(self, sink):
        self.sink = sink
        self.session = uuid4().hex
        self.lock = threading.Lock()
        self.pending = 1
        self.turn = 0
        self.outcome = None

    def retain(self):
        with self.lock:
            if self.pending == 0:
                return False
            self.pending += 1
            self.turn += 1
            return self.turn

    def done(self):
        with self.lock:
            self.pending -= 1
            if self.pending or not self.turn:
                return
        event = dict(
            event_type="session_close",
            session_id=self.session,
            idempotency_key=self.session,
        )
        if getattr(self.sink, "path", None):
            self.sink.put(event, outcome=self.outcome)
        else:
            self.sink.put(event)


@contextmanager
def scope(role=None, *, sink=_inherit, tool=None):
    """Nested agent steps share one execution. Local-only runs create no records."""
    binding = _sink.set(sink) if sink is not _inherit else None
    output = current()
    parent = _run.get()
    root = output is not None and (parent is None or output is not parent.sink)
    run = _Run(output) if root else parent
    token = _run.set(run)
    who = _role.set(_label(role, _role.get()) if role else _role.get())
    origin = _tool.set(_label(tool) if tool else _tool.get())
    step = _step.set(
        (uuid4().hex, _step.get()[0] if _step.get() else None) if output else None
    )
    try:
        yield
    finally:
        _step.reset(step)
        _tool.reset(origin)
        _role.reset(who)
        _run.reset(token)
        if binding is not None:
            _sink.reset(binding)
        if root:
            run.done()


def owned_run(fn):
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        with scope(sink=self._ai_meter):
            return fn(self, *args, **kwargs)

    return wrapped


def agent_run(fn):
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        with scope(getattr(self, "agent_id", None) or "agent"):
            run = _run.get()
            try:
                result = fn(self, *args, **kwargs)
            except BaseException:
                if run:
                    run.outcome = "failed"
                raise
            if run:
                meta = getattr(result, "metadata", None) or {}
                if isinstance(meta, dict):
                    partial = any(
                        meta.get(k)
                        for k in ("incomplete", "max_turns_exceeded", "missing_source")
                    )
                    run.outcome = (
                        "failed"
                        if meta.get("error")
                        else ("partial" if partial else "completed")
                    )
            return result

    return wrapped


def stream_run(fn):
    """Share one run across fallbacks without leaking context across yields."""

    @wraps(fn)
    async def wrapped(*args, **kwargs):
        it = fn(*args, **kwargs)
        output = getattr(args[0], "_ai_meter", current())
        own = output is not None and (
            _run.get() is None or _run.get().sink is not output
        )
        run = _Run(output) if own else _run.get()
        try:
            while True:
                binding = _sink.set(output)
                token = _run.set(run)
                try:
                    value = await anext(it)
                except StopAsyncIteration:
                    break
                finally:
                    _run.reset(token)
                    _sink.reset(binding)
                yield value
        finally:
            try:
                await it.aclose()
            finally:
                if own:
                    run.done()

    return wrapped


class RunContext:
    """ASGI context only. Never read request data or emit HTTP events."""

    def __init__(self, app, state):
        self.app = app
        self.state = state

    async def __call__(self, request_scope, receive, send):
        if request_scope["type"] != "http":
            return await self.app(request_scope, receive, send)
        foreground = _foreground.set(
            request_scope.get("path") == "/v1/chat/completions"
        )
        try:
            with scope(sink=self.state.ai_meter):
                run = _run.get()
                if (
                    _foreground.get()
                    and request_scope.get("method") == "POST"
                    and run is not None
                    and getattr(run.sink, "path", None)
                ):
                    return await chat_latency.track_chat(
                        self.app, request_scope, receive, send, run.sink, run.session
                    )
                return await self.app(request_scope, receive, send)
        finally:
            _foreground.reset(foreground)


def _get(obj, name):
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


def _number(obj, *keys):
    for key in keys:
        v = _get(obj, key)
        if type(v) in (int, float) and 0 <= v < 1e15 and math.isfinite(v):
            return v
    return None


def _provider_times(provider, data, timing):
    """Merge reported snapshots in milliseconds. Never infer a missing phase."""
    if provider == "ollama":
        sources = (data,)
        scale = 1e-6  # Ollama durations are nanoseconds.
        fields = (
            ("prompt_eval_duration", "prompt_ms"),
            ("eval_duration", "generation_ms"),
            ("total_duration", "provider_total_ms"),
        )
    else:
        # Groq can send timings under x_groq.usage alongside ordinary usage.
        sources = (_get(_get(data, "x_groq"), "usage"), _get(data, "usage"))
        scale = 1000
        fields = (
            ("queue_time", "queue_ms"),
            ("prompt_time", "prompt_ms"),
            ("completion_time", "generation_ms"),
            ("total_time", "provider_total_ms"),
        )
    for source in sources:
        if source is None:
            continue
        for key, name in fields:
            value = _number(source, key)
            if value is not None:
                timing[name] = round(value * scale, 3)


class Attempt:
    """A single provider attempt, including the complete lifetime of its stream."""

    def __init__(
        self,
        provider,
        model,
        *,
        stream=False,
        characters=None,
        run=None,
        reported=False,
    ):
        self.provider = _label(provider)
        self.model = _label(model)
        self.stream = stream
        self.characters = characters
        self.reported = reported
        self._timer = None
        self._request_start = None
        self.timing = {}
        self.compression = _prompt_sizes.get()
        self.sink = run.sink if run else current()
        self.started = time.monotonic()
        self.started_at = time.time()
        self.kind = "report" if reported else _kind.get()
        self.estimated = None
        self.reservation = None
        self.request_tokens = 0
        self.status = None
        self.failed = False
        self.units = {}
        self.extra = {}
        self.first = None
        self.requests = 0
        if self.sink is None:
            return
        run = run or _run.get()
        turn = run.retain() if run and run.sink is self.sink else None
        if not turn:
            run = _Run(self.sink)
            turn = run.retain()
            run.done()
        self.run = run
        self.turn = turn
        self.role = _role.get()
        self.step = _step.get()
        self.tool = _tool.get()
        self.key = uuid4().hex

    def start_timing(self):
        if self._request_start is None and not self.reported:
            self._request_start = time.perf_counter_ns()
            self._timer = chat_latency.begin("provider")

    def __enter__(self):
        self.start_timing()
        return self

    def prepare(self, payload):
        """Keep only a numeric fallback for JSON chat payloads without usage."""
        quotas = getattr(self.sink, "quotas", None)
        if not isinstance(payload, dict) or not (
            getattr(self.sink, "path", None) or quotas
        ):
            return
        if "messages" not in payload:
            return
        try:
            prompt = {
                k: payload[k] for k in ("system", "messages", "tools") if k in payload
            }
            size = len(json.dumps(prompt, ensure_ascii=False, separators=(",", ":")))
            self.estimated = (size + 3) // 4
        except (ValueError, TypeError, RecursionError):
            pass
        if quotas:
            try:
                cap = (
                    payload.get("max_completion_tokens")
                    or payload.get("max_tokens")
                    or 0
                )
                self.request_tokens = (self.estimated or 0) + cap
                from friday.engine.credit_budget import CAPS, PUBLIC_PROVIDERS

                if self.provider in PUBLIC_PROVIDERS:
                    # Allow for JSON, schemas and tokenizer differences before
                    # dispatch. An interrupted stream keeps this full hold.
                    self.request_tokens = (
                        len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
                        + 512 + 32 * len(payload["messages"]) + cap
                    )
                self.reservation = quotas.reserve(
                    self.provider,
                    self.model,
                    self.request_tokens,
                    background=not _foreground.get(),
                    **({"output": cap} if self.provider in CAPS else {}),
                )
            except BaseException:
                # Admission was denied. No outbound request occurred.
                self.run.done()
                self.sink = None
                raise

    def response(self, response):
        self.status = _number(response, "status_code")
        if self.reservation:
            self.reservation.observe_headers(response.headers)

    def __exit__(self, kind, exc, tb):
        self.finish(exc)

    def finish(self, exc=None):
        if self._request_start is not None:
            # Match the Chat provider interval, excluding admission and accounting.
            self.timing["request_ms"] = round(
                (time.perf_counter_ns() - self._request_start) / 1e6, 3
            )
        if self._timer is not None:
            self._timer.leave("provider")
            self._timer = None
        if self.sink is None:
            return
        try:
            status = self.status or _number(exc, "status_code")
            if status is None and exc is not None:
                status = _number(_get(exc, "response"), "status_code")
            ok = not (exc is not None or self.failed or (status and status >= 300))
            if self.reservation:
                from friday.engine.recovery import retry_after

                try:
                    self.reservation.finish(
                        status,
                        self.units,
                        cached=self.extra.get("cache_read_tokens", 0),
                        delay=retry_after(exc) if exc else None,
                        failed=not ok,
                    )
                except Exception:
                    _log.warning("Quota usage unknown, keeping the reservation")
            elapsed = int(1000 * (time.monotonic() - self.started))
            event = dict(
                session_id=self.run.session,
                turn_number=self.turn,
                agent_id=self.role,
                idempotency_key=self.key,
                provider=self.provider,
                model=self.model,
                success=ok,
                **self.units,
            )
            if self.provider == "nvidia" and self.model.startswith("private/nvidia/"):
                # A caller may only have a deployment ID, e.g. a provider report.
                event["model"] = self.model.removeprefix("private/")
                self.extra.setdefault("metadata", {"original_model_id": self.model})
            if self.reported:
                self.extra["source"] = "provider_report"
            else:
                event["latency_ms"] = elapsed
            if self.tool:
                self.extra["tool_name"] = self.tool
            if self.stream:
                event.update(stream=True, stream_interrupted=not ok)
                if self.first is not None:
                    event["first_token_latency_ms"] = self.first
            if self.characters is not None and ok:
                event["modalities"] = {"characters": self.characters}
            if "audio_seconds" in self.extra:
                event.setdefault("modalities", {})["audio_seconds"] = self.extra.pop(
                    "audio_seconds"
                )
            if status is not None:
                self.extra["provider_status"] = status
            if self.kind in ("initial", "retry", "fallback", "report"):
                self.extra["attempt_kind"] = self.kind
            if self.step:
                self.extra["step_id"], self.extra["parent_step_id"] = self.step
            event["extra"] = self.extra
            if getattr(self.sink, "path", None):
                self.sink.put(
                    event,
                    kind=self.kind,
                    estimated=self.estimated,
                    started=self.started_at,
                    timing=self.timing,
                    **({"compression": self.compression} if self.compression else {}),
                )
            else:
                self.sink.put(event)
        except Exception:
            _log.warning("Unable to record AI usage")
        finally:
            self.run.done()
            self.sink = None

    def observe(self, chunk):
        """Extract numeric usage and model ID. Stream snapshots replace totals."""
        if self.sink is None:
            return
        try:
            self._observe(chunk)
        except Exception:
            # Unfamiliar provider payloads still count as attempts.
            pass

    def _observe(self, chunk):
        if self.stream and self.first is None:
            choices = _get(chunk, "choices")
            delta = _get(choices[0], "delta") if choices else _get(chunk, "delta")
            if (
                isinstance(chunk, str)
                or _get(delta, "content")
                or _get(delta, "text")
                or _get(delta, "tool_calls")
                or _get(chunk, "candidates")
                or _get(_get(chunk, "message"), "content")
            ):
                self.first = int(1000 * (time.monotonic() - self.started))
        if _get(chunk, "error") or _get(chunk, "type") in ("error", "response.failed"):
            self.failed = True
        data = _get(chunk, "response") or chunk
        if isinstance(data, str):
            data = chunk
        if _get(chunk, "type") == "message_start":
            data = _get(chunk, "message")
        reported = _label(_get(data, "model") or _get(data, "model_version"), None)
        if reported and self.provider == "nvidia":
            # NIM can return a private deployment name that also drops parts of
            # the public SKU. Price the exact model requested on this attempt.
            if reported != self.model or "metadata" not in self.extra:
                self.extra["metadata"] = {"original_model_id": reported}
            if self.model == "unknown":
                self.model = reported
        elif reported and self.provider not in ("vaaya", "nabh", "sarvam", "freemodel"):
            # Keep exact allowlisted public model IDs for the shared budget.
            self.model = reported
        if self.provider == "nabh" and self.reservation:
            from friday.engine.credit_budget import amount

            cost = amount(_get(data, "cost_inr"))
            balance = amount(_get(data, "balance_inr"))
            if cost is not None:
                self.reservation.cost = cost
            if balance is not None:
                self.reservation.balance = balance
        usage = (
            _get(data, "usage")
            or _get(_get(data, "x_groq"), "usage")
            or _get(data, "usage_metadata")
            or _get(data, "usageMetadata")
            or data
        )
        for name, keys in (
            (
                "input_tokens",
                (
                    "input_tokens",
                    "prompt_tokens",
                    "prompt_token_count",
                    "promptTokenCount",
                    "prompt_eval_count",
                ),
            ),
            (
                "output_tokens",
                (
                    "output_tokens",
                    "completion_tokens",
                    "candidates_token_count",
                    "candidatesTokenCount",
                    "eval_count",
                ),
            ),
        ):
            n = _number(usage, *keys)
            if n is not None:
                self.units[name] = int(n)
        for name, value in (
            ("credits", _number(usage, "credits")),
            ("audio_seconds", _number(_get(data, "metadata"), "duration")),
            ("audio_seconds", _number(data, "duration", "duration_seconds")),
            (
                "cache_read_tokens",
                _number(
                    usage,
                    "cache_read_input_tokens",
                    "cachedContentTokenCount",
                    "cached_content_token_count",
                ),
            ),
            (
                "cache_read_tokens",
                _number(_get(usage, "prompt_tokens_details"), "cached_tokens"),
            ),
            ("cache_write_tokens", _number(usage, "cache_creation_input_tokens")),
            (
                "thinking_tokens",
                _number(usage, "thoughtsTokenCount", "thoughts_token_count"),
            ),
            (
                "thinking_tokens",
                _number(_get(usage, "completion_tokens_details"), "reasoning_tokens"),
            ),
        ):
            if value is not None:
                self.extra[name] = value
        if not self.reported and getattr(self.sink, "path", None):
            _provider_times(self.provider, data, self.timing)


def reported_call(provider, model, usage, *, failed=False):
    """Only accept a single assistant message's usage from an external runner."""
    if current() is None or not isinstance(usage, dict):
        return
    normalized = dict(usage)
    for field in ("input", "output"):
        if field in usage:
            normalized.setdefault(field + "_tokens", usage[field])
    if (
        _number(
            normalized,
            "input_tokens",
            "output_tokens",
            "prompt_tokens",
            "completion_tokens",
        )
        is None
    ):
        return
    with Attempt(provider, model, reported=True) as attempt:
        attempt.failed = failed
        attempt.observe({"usage": normalized})


def post(provider, model, send, /, *args, **kwargs):
    """Raw HTTP inference. Observe the unmodified response before local estimates."""
    if current() is None:
        return send(*args, **kwargs)
    attempt = Attempt(provider, model)
    attempt.prepare(kwargs.get("json"))
    with attempt:
        response = send(*args, **kwargs)
        attempt.response(response)
        try:
            attempt.observe(response.json())
        except Exception:
            pass
        return response


@asynccontextmanager
async def http_stream(provider, model, client, /, *args, **kwargs):
    attempt = Attempt(provider, model, stream=True)
    attempt.prepare(kwargs.get("json"))
    with attempt:
        async with client.stream(*args, **kwargs) as response:
            attempt.response(response)
            yield response, attempt


# SDK retries occur inside create(). Observe only the particular SDK client's
# HTTP stack, and only for the duration of a declared model operation.
_active = ContextVar("active_ai_call", default=None)
_hybrid = ContextVar("hybrid_ai_run", default=False)


@contextmanager
def hybrid_run():
    """Limit the existing hybrid SDK adapters to the active agent execution."""
    token = _hybrid.set(True)
    try:
        yield
    finally:
        _hybrid.reset(token)


def hybrid_create(provider, original, resource, /, *args, **kwargs):
    """Cover third-party calls that skip Friday's explicit SDK helpers."""
    if not _hybrid.get() or _active.get() is not None or current() is None:
        return original(resource, *args, **kwargs)
    return invoke(provider, original.__get__(resource), *args, **kwargs)


def _request(request):
    active = _active.get()
    if active is None or request.method != "POST":
        return
    # An SDK can catch a quota denial as a connection error and try again.
    # Never let it send an unreserved request after the local guard fired.
    if active.denied is not None:
        raise active.denied
    if active.attempt.requests:
        # A subsequent SDK send proves the previous attempt was retried.
        old = active.attempt
        active.attempt = Attempt(
            old.provider, old.model, stream=old.stream, run=old.run
        )
        active.attempt.kind = "retry"
        active.attempt.estimated = old.estimated
        active.attempt.role, active.attempt.step, active.attempt.tool = (
            old.role,
            old.step,
            old.tool,
        )
        old.failed = True
        old.finish()
        if old.reservation:
            try:
                active.attempt.request_tokens = old.request_tokens
                active.attempt.reservation = old.reservation.quotas.reserve(
                    old.provider,
                    old.model,
                    old.request_tokens,
                    background=not _foreground.get(),
                )
            except BaseException as exc:
                active.denied = exc
                active.attempt.run.done()
                active.attempt.sink = None
                raise
    active.attempt.start_timing()
    active.attempt.requests += 1


def _response(response):
    active = _active.get()
    if active is not None:
        active.attempt.response(response)


class _SDKCall:
    """Observe per-client retries without modifying the provider's retry policy."""

    def __init__(self, provider, model, function, streaming):
        self.denied = None
        self.attempt = Attempt(provider, model, stream=streaming)
        resource = getattr(function, "__self__", None)
        client = getattr(getattr(resource, "_client", None), "_client", None)
        if provider == "gemini":
            client = getattr(
                getattr(resource, "_api_client", None), "_httpx_client", None
            )
        # Anthropic uses httpx2. Both expose the same mutable hook lists.
        hooks = getattr(client, "event_hooks", None)
        if isinstance(hooks, dict) and all(
            isinstance(hooks.get(name), list) for name in ("request", "response")
        ):
            with _guard:
                if _request not in hooks["request"]:
                    hooks["request"].append(_request)
                    hooks["response"].append(_response)

    @contextmanager
    def sending(self):
        token = _active.set(self)
        self.attempt.start_timing()
        try:
            yield
        except BaseException as exc:
            self.attempt.finish(exc)
            if self.denied is not None and exc is not self.denied:
                raise self.denied from exc
            raise
        finally:
            _active.reset(token)

    def chunks(self, result):
        try:
            iterator = iter(result)
            end = object()
            while True:
                # Some SDKs defer the network call until the first next().
                with self.sending():
                    chunk = next(iterator, end)
                if chunk is end:
                    break
                self.attempt.observe(chunk)
                yield chunk
        except BaseException as exc:
            self.attempt.finish(exc)
            raise
        else:
            self.attempt.finish()
        finally:
            close = getattr(result, "close", None)
            if callable(close):
                close()


@contextmanager
def message_stream(messages, /, **kwargs):
    """Anthropic sends its request when entering the stream manager."""
    if current() is None:
        with messages.stream(**kwargs) as stream:
            yield stream, Attempt("anthropic", kwargs.get("model"), stream=True)
        return
    call = _SDKCall("anthropic", kwargs.get("model"), messages.stream, True)
    call.attempt.prepare(kwargs)
    with ExitStack() as stack:
        with call.sending():
            stream = stack.enter_context(messages.stream(**kwargs))
        with call.attempt:
            yield stream, call.attempt


def invoke(provider, function, /, *args, _stream=False, _images=False, **kwargs):
    """Invoke an SDK without changing exceptions, results or retry policy."""
    if current() is None:
        return function(*args, **kwargs)
    streaming = kwargs.get("stream", False) or _stream
    if streaming and provider in ("openai", "groq", "openrouter"):
        kwargs.setdefault("stream_options", {"include_usage": True})
    model = "search" if provider == "tavily" else kwargs.get("model")
    call = _SDKCall(provider, model, function, streaming)
    call.attempt.prepare(kwargs)
    with call.sending():
        result = function(*args, **kwargs)
    if streaming:
        return call.chunks(result)
    call.attempt.observe(result)
    if _images and isinstance(_get(result, "data"), list):
        call.attempt.units["modalities"] = {"image_count": len(_get(result, "data"))}
    call.attempt.finish()
    return result
