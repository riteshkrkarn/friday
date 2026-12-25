"""Request-scoped cancellation shared with synchronous inference routing."""

from __future__ import annotations

from concurrent.futures import Future
from contextvars import ContextVar, Token, copy_context
from threading import BoundedSemaphore, Event, Thread
from time import monotonic

_cancel_event: ContextVar[Event | None] = ContextVar("friday_inference_cancel", default=None)
_slots = BoundedSemaphore(8)


def set_inference_cancel_event(event: Event | None) -> Token:
    return _cancel_event.set(event)


def reset_inference_cancel_event(token: Token) -> None:
    _cancel_event.reset(token)


def raise_if_inference_cancelled() -> None:
    event = _cancel_event.get()
    if event is not None and event.is_set():
        raise RuntimeError("Request stopped before the next inference step")


def generate_cancellable(engine, messages, *, wait_until=None, **kwargs):
    """Release the agent lock on cancellation even if an SDK is still waiting."""
    event = _cancel_event.get()
    if event is None and wait_until is None:
        return engine.generate(messages, **kwargs)
    from friday.engine.multi import fallback_router

    raise_if_inference_cancelled()
    router = fallback_router(engine)
    context = copy_context()
    result = Future()
    if not _slots.acquire(blocking=False):
        raise RuntimeError("Previous inference calls are still running")

    def check_deadline():
        if wait_until is not None and monotonic() >= wait_until:
            raise TimeoutError("Inference deadline reached")

    def invoke():
        try:
            check_deadline()
            raise_if_inference_cancelled()
            result.set_result(engine.generate(messages, **kwargs))
        except BaseException as exc:
            result.set_exception(exc)
        finally:
            _slots.release()

    try:
        Thread(target=context.run, args=(invoke,), name="friday-inference", daemon=True).start()
    except BaseException:
        _slots.release()
        raise
    while not result.done():
        check_deadline()
        try:
            result.result(timeout=0.05)
        except TimeoutError:
            pass
        raise_if_inference_cancelled()
    raise_if_inference_cancelled()
    check_deadline()
    response = result.result()
    if router is not None:
        router.restore_active_model(context)
    return response
