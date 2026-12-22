"""Reserve time for Friday to report partial results before the chat deadline."""

from contextlib import contextmanager
from threading import Event
from time import monotonic

from openjarvis.core import ai_metering as meter
from openjarvis.engine.cancellation import (
    reset_inference_cancel_event,
    set_inference_cancel_event,
)

SELECTION_SECONDS = 15.0
INTERPRETATION_SECONDS = 30.0


class _Stop(Event):
    """Propagate parent cancellation without cancelling the parent on expiry."""

    def __init__(self, parent, deadline):
        super().__init__()
        self.parent = parent
        self.deadline = deadline

    def is_set(self):
        return (
            super().is_set()
            or (self.parent is not None and self.parent.is_set())
            or (self.deadline is not None and monotonic() >= self.deadline)
        )


@contextmanager
def specialist_budget(executor, deadline, generate):
    original = executor._cancel_event
    stop = _Stop(original, deadline)
    executor._cancel_event = stop

    def select(messages, *, interpretation=False):
        # Selection is optional. Leave time for a local answer even when
        # the SDK is blocked. The inference pool bounds outstanding calls.
        now = monotonic()
        end = now + (INTERPRETATION_SECONDS if interpretation else SELECTION_SECONDS)
        if deadline is not None:
            end = min(end, now + max(0, deadline - now) * 0.8)
        token = set_inference_cancel_event(_Stop(stop, end))
        try:
            if interpretation:
                with meter.scope("planning"):
                    return generate(messages, response_format={"type": "json_object"})
            with meter.scope("research"):
                return generate(messages)
        finally:
            reset_inference_cancel_event(token)

    try:
        yield select
    finally:
        executor._cancel_event = original
