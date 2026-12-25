"""Short-lived signals for choosing among configured fallback models."""

from __future__ import annotations

from collections import deque
from math import isfinite
from statistics import median
from threading import Lock
from time import monotonic

from friday.engine.credit_budget import PUBLIC_PREFIXES
from friday.engine.recovery import can_retry, retry_after, status_for


class RouteHealth:
    """Keep timings in memory per router, without recording prompts or outputs."""

    def __init__(self, fallbacks, clock=monotonic):
        self.models = frozenset(name for name, _ in fallbacks)
        self.clock = clock
        self.lock = Lock()
        self.samples = {}
        self.until = {}

    def success(self, name, kind, elapsed):
        if name not in self.models:
            return
        with self.lock:
            samples = self.samples.setdefault((name, kind), deque(maxlen=7))
            samples.append((self.clock(), elapsed))

    def failure(self, name, exc):
        if name not in self.models or not can_retry(exc):
            return
        delay = retry_after(exc)
        if not isinstance(delay, (float, int)) or not isfinite(delay):
            delay = 30 if status_for(exc) == 429 else 5
        with self.lock:
            self.until[name] = max(self.until.get(name, 0), self.clock() + delay)

    def ready(self, name):
        with self.lock:
            return self.until.get(name, 0) <= self.clock()

    def prioritize(self, routes, kind):
        """Leave the primary pinned and keep the order when evidence is thin."""
        if len(routes) < 3:
            return
        now = self.clock()
        with self.lock:
            ready, cooling = [], []
            for route in routes[1:]:
                target = cooling if self.until.get(route[0], 0) > now else ready
                target.append(route)

            def latency(name):
                recent = [
                    duration
                    for at, duration in self.samples.get((name, kind), ())
                    if at > now - 300
                ]
                return median(recent) if len(recent) >= 3 else None

            # Avoid oscillation on small changes. Never promote a model based
            # on a different request type or one unusually fast response.
            if len(ready) > 1:
                first = latency(ready[0][0])
                if first is not None:
                    limit = first * 0.8
                    best = 0
                    for index, (name, _) in enumerate(ready[1:], 1):
                        # Public gateway priority comes from the profile.
                        # A faster sample must not override that order.
                        if name.startswith(PUBLIC_PREFIXES):
                            continue
                        value = latency(name)
                        if value is not None and value < limit:
                            best, limit = index, value
                    if best:
                        ready.insert(0, ready.pop(best))
            routes[1:] = ready + cooling
