"""Exclusive wall time for one Chat response, shared with its worker threads."""

from __future__ import annotations

import asyncio
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import perf_counter_ns

_current: ContextVar[ChatTimer | None] = ContextVar("chat_timer", default=None)
_STAGES = ("provider", "tool", "validation")


class ChatTimer:
    """Charge overlaps once, giving a provider inside a tool first priority."""

    def __init__(self):
        self.lock = Lock()
        self.active = dict.fromkeys(_STAGES, 0)
        self.counts = dict.fromkeys(_STAGES, 0)
        self.elapsed = dict.fromkeys((*_STAGES, "preprocessing", "other"), 0)
        self.local = "preprocessing"
        self.closed = False
        self.start = self.last = perf_counter_ns()

    def _advance(self):
        now = perf_counter_ns()
        stage = next((s for s in _STAGES if self.active[s]), self.local)
        self.elapsed[stage] += now - self.last
        self.last = now

    def enter(self, stage):
        with self.lock:
            if self.closed:
                return
            self._advance()
            self.local = "other"
            self.active[stage] += 1
            self.counts[stage] += 1

    def leave(self, stage):
        with self.lock:
            if not self.closed:
                self._advance()
                self.active[stage] -= 1

    def finish(self):
        with self.lock:
            if not self.closed:
                self._advance()
                self.closed = True
            return {
                "total_ms": round((self.last - self.start) / 1e6, 3),
                **{f"{k}_ms": round(v / 1e6, 3) for k, v in self.elapsed.items()},
                **{f"{k}_count": v for k, v in self.counts.items()},
            }


def begin(stage):
    timer = _current.get()
    if timer is not None:
        timer.enter(stage)
    return timer


@contextmanager
def measure(stage):
    timer = begin(stage)
    try:
        yield
    finally:
        if timer is not None:
            timer.leave(stage)


async def track_chat(app, scope, receive, send, sink, session):
    """Stop on the last body frame, before Starlette runs background tasks."""
    timer = ChatTimer()
    token = _current.set(timer)
    status = None
    stream = False
    result = None

    async def observed_send(message):
        nonlocal status, stream, result
        if message["type"] == "http.response.start":
            status = message["status"]
            stream = any(
                key.lower() == b"content-type"
                and value.startswith(b"text/event-stream")
                for key, value in message.get("headers", ())
            )
        await send(message)
        if message["type"] == "http.response.body" and not message.get("more_body"):
            result = timer.finish()

    try:
        return await app(scope, receive, observed_send)
    finally:
        _current.reset(token)
        data = result if result is not None else timer.finish()
        data.update(http_status=status, stream=stream, interrupted=result is None)
        try:
            await asyncio.to_thread(sink.record_chat_latency, session, data)
        except Exception:
            logging.getLogger(__name__).warning("Chat latency record unavailable")
