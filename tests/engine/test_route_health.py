"""Fallback ranking never creates a route, changes the primary or adds retries."""

import pytest

from friday.engine._base import EngineConnectionError
from friday.engine.multi import MultiEngine
from friday.engine.public_chat import FLASH, NABH
from friday.engine.quotas import Limited
from friday.engine.route_health import RouteHealth
from friday.engine.vaaya import PRIMARY as VAAYA
from tests.engine.test_configured_fallbacks import FakeEngine


def configured():
    first = FakeEngine("first", error=EngineConnectionError("offline"))
    slow, fast = FakeEngine("slow"), FakeEngine("fast")
    router = MultiEngine(
        [(e.model, e) for e in (first, slow, fast)],
        fallbacks=[(e.model, e.model) for e in (first, slow, fast)],
    )
    return router, first, slow, fast


def train(router, kind="text", speed=0.3, count=3):
    for _ in range(count):
        router._health.success("slow", kind, 1)
        router._health.success("fast", kind, speed)


def test_uses_faster_approved_backup_only_after_primary_failure():
    router, first, slow, fast = configured()
    train(router)
    assert router.generate([], model="first")["model"] == "fast"
    assert first.calls == ["first"] and not slow.calls and fast.calls == ["fast"]
    assert router.generate([], model="first", tools=[{}])["model"] == "slow"
    assert router.generate([], model="slow")["model"] == "slow"
    fast.error = EngineConnectionError("failed")
    with pytest.raises(EngineConnectionError):
        router.generate([], model="first")
    assert len(slow.calls) == 2  # No third attempt.


def test_learns_from_ordinary_sends_without_probing(monkeypatch):
    router, first, slow, fast = configured()
    now = 0
    router._health = RouteHealth(router._fallbacks, lambda: now)
    original = FakeEngine.generate

    def measured(engine, *args, **kwargs):
        nonlocal now
        now += {"first": 0, "slow": 1, "fast": 0.3}[engine.model]
        return original(engine, *args, **kwargs)

    monkeypatch.setattr(FakeEngine, "generate", measured)
    for name in ("slow", "fast"):
        for _ in range(3):
            router.generate([], model=name)
    start = now
    assert router.generate([], model="first")["model"] == "fast"
    assert now - start == pytest.approx(0.3)
    assert len(first.calls) == 1 and len(slow.calls) == 3 and len(fast.calls) == 4


@pytest.mark.parametrize("kind", ["text", "tools", "stream", "stream_tools"])
def test_public_order_survives_faster_timings_but_respects_cooldowns(kind):
    primary = "groq/openai/gpt-oss-120b"
    configured = [(m, m.partition("/")[0]) for m in (primary, VAAYA, FLASH, NABH)]
    now = 10
    health = RouteHealth(configured, lambda: now)
    for _ in range(3):
        health.success(VAAYA, kind, 3)
        health.success(FLASH, kind, 2)
        health.success(NABH, kind, 1)

    def ready():
        routes = configured.copy()
        health.prioritize(routes, kind)
        return [name for name, _ in routes if health.ready(name)]

    assert ready() == [primary, VAAYA, FLASH, NABH]
    health.failure(VAAYA, Limited(60))
    assert ready() == [primary, FLASH, NABH]
    health.failure(FLASH, Limited(30))
    assert ready() == [primary, NABH]
    now += 30
    assert ready() == [primary, FLASH, NABH]
    now += 30
    assert ready() == [primary, VAAYA, FLASH, NABH]


def test_malformed_retry_window_cannot_permanently_demote_a_route():
    router, _, _, _ = configured()
    now = 1
    router._health = RouteHealth(router._fallbacks, lambda: now)
    router._health.failure("slow", Limited(float("inf")))
    now += 31
    assert router.generate([], model="first")["model"] == "slow"


@pytest.mark.parametrize("speed,count,age", [(0.2, 2, 0), (0.9, 3, 0), (0.2, 3, 301)])
def test_insufficient_evidence_preserves_order(speed, count, age):
    router, _, _, _ = configured()
    now = 1000
    router._health = RouteHealth(router._fallbacks, lambda: now)
    train(router, speed=speed, count=count)
    now += age
    assert router.generate([], model="first")["model"] == "slow"


def test_rate_limit_deprioritizes_only_until_retry_time():
    router, first, slow, fast = configured()
    now = 1
    router._health = RouteHealth(router._fallbacks, lambda: now)
    slow.error = Limited(30)
    with pytest.raises(Limited):
        router.generate([], model="first")
    slow.error = None
    assert router.generate([], model="first")["model"] == "fast"
    now += 30
    assert router.generate([], model="first")["model"] == "slow"
    assert len(first.calls) == 3 and len(slow.calls) == 2 and len(fast.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["stream", "stream_full"])
async def test_stream_uses_own_samples_and_never_restarts_partial_output(method):
    router, first, slow, fast = configured()
    train(router, kind="stream")
    assert [part async for part in getattr(router, method)([], model="first")]
    assert fast.calls == ["fast"] and not slow.calls
    first.partial = True
    with pytest.raises(EngineConnectionError):
        async for _ in getattr(router, method)([], model="first"):
            pass
    assert fast.calls == ["fast"] and not slow.calls
