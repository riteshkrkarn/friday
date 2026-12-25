"""One shared recovery allowance for an interactive request and its workers."""

from __future__ import annotations

import math
import random
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from email.utils import parsedate_to_datetime

import httpx

from friday.engine._base import EngineConnectionError
from friday.engine.cancellation import raise_if_inference_cancelled
from friday.engine.quotas import Limited


class Recovery:
    def __init__(self):
        self.used = False
        self.lock = threading.Lock()
        self.selected = {}

    def claim(self):
        raise_if_inference_cancelled()
        with self.lock:
            if self.used:
                return False
            self.used = True
            return True


_recovery = ContextVar("friday_recovery", default=None)


@contextmanager
def recovery_scope():
    if _recovery.get() is not None:
        yield
        return
    token = _recovery.set(Recovery())
    try:
        yield
    finally:
        _recovery.reset(token)


def recovery():
    return _recovery.get() or Recovery()


def in_recovery_scope() -> bool:
    """A router or interactive agent already owns the recovery decision."""
    return _recovery.get() is not None


def response_for(exc):
    response = getattr(exc, "response", None)
    if response is None and isinstance(exc, EngineConnectionError):
        response = getattr(exc.__cause__, "response", None)
    return response


def status_for(exc):
    return getattr(exc, "status_code", None) or getattr(
        response_for(exc), "status_code", None
    )


def retry_after(exc):
    headers = getattr(response_for(exc), "headers", None) or {}
    value = headers.get("retry-after") or headers.get("Retry-After")
    if value is None:
        return getattr(exc, "retry_seconds", None)
    return parse_delay(value)


def parse_delay(value):
    try:
        delay = float(value)
    except (TypeError, ValueError):
        try:
            delay = parsedate_to_datetime(value).timestamp() - time.time()
        except (ValueError, TypeError, OverflowError, OSError):
            return math.inf
    return max(0, delay) if math.isfinite(delay) else math.inf


def can_retry(exc):
    if getattr(exc, "is_context_length_error", False):
        return False
    status = status_for(exc)
    if isinstance(status, int):
        return (
            status in (404, 408, 429)
            or 500 <= status < 600
            or (status in (400, 410) and isinstance(exc, EngineConnectionError))
        )
    return isinstance(
        exc,
        (EngineConnectionError, httpx.TransportError, ConnectionError, TimeoutError),
    ) or type(exc).__name__ in ("APIConnectionError", "APITimeoutError")


def retry_delay(exc):
    """Only pre-output transient failures can be retried on the same model."""
    if not can_retry(exc) or status_for(exc) in (400, 404, 410):
        return None
    delay = retry_after(exc)
    if delay is None and hasattr(exc, "retry_seconds"):
        return None
    if delay is None:
        delay = 0.25 if status_for(exc) in (429, 503) else random.uniform(0.25, 0.75)
    if delay > 2 or not recovery().claim():
        return None
    return max(0.25, delay)


def can_switch(exc, routes, index, budget, *, model_limit=False):
    if index or len(routes) < 2 or not can_retry(exc):
        return False
    if model_limit:
        # Local model denials sent nothing. A real 429 still consumes the
        # single recovery attempt shared across the request's tool steps.
        return isinstance(exc, Limited) or budget.claim()
    if status_for(exc) == 429:
        # Treat a limit as shared unless there is an independent provider.
        model, engine = routes[index]
        for pos, (candidate, target) in enumerate(routes[1:], 1):
            if target is not engine and not (
                candidate.startswith("groq/") and model.startswith("groq/")
            ):
                routes[1] = routes[pos]
                break
        else:
            return False
    return budget.claim()
