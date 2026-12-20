"""Request-scoped cancellation shared with synchronous inference routing."""

from __future__ import annotations

from contextvars import ContextVar, Token
from threading import Event

_cancel_event: ContextVar[Event | None] = ContextVar("openjarvis_inference_cancel", default=None)


def set_inference_cancel_event(event: Event | None) -> Token:
    return _cancel_event.set(event)


def reset_inference_cancel_event(token: Token) -> None:
    _cancel_event.reset(token)


def raise_if_inference_cancelled() -> None:
    event = _cancel_event.get()
    if event is not None and event.is_set():
        raise RuntimeError("Request stopped before the next inference step")
