"""No network access. Exercise real SQLite reservations and provider adapters."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from friday.core import ai_metering as meter
from friday.core.config import JarvisConfig, load_config
from friday.engine.nim import NIMEngine
from friday.engine.quotas import Limited, Quotas


def test_shipped_limits():
    cfg = load_config(Path("configs/friday/config.toml"))
    assert cfg.intelligence.provider_limits["groq"]["rpm"] == 10
    assert "nvidia" in cfg.intelligence.provider_limits
    assert cfg.intelligence.provider_limits["cloudflare"]["neurons_per_day"] == 8000
    assert len(cfg.intelligence.fallbacks) == 7


def test_last_slot_shared_by_workers_and_models(tmp_path):
    path = tmp_path / "limits.db"

    def send(i):
        quota = Quotas(path, {"groq": {"rpm": 1}})
        try:
            quota.reserve("groq", str(i), 12)
        except Limited:
            return 0
        return 1

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(send, range(8))) == 1


def test_conservative_reservation_actuals_and_rollover(tmp_path):
    now = 1
    path = tmp_path / "quota.db"
    limits = {"groq": {"tpm": 100, "tpd": 130, "rpd": 3}}
    quota = Quotas(path, limits, lambda: now)
    r = quota.reserve("groq", "a", 100)
    with pytest.raises(Limited):
        quota.reserve("groq", "b", 1)
    r.finish(200, {"input_tokens": 60, "output_tokens": 20}, cached=10)
    quota.reserve("groq", "b", 30).finish(200, {})
    with pytest.raises(Limited) as blocked:
        quota.reserve("groq", "a", 1)
    assert blocked.value.retry_seconds == 60
    now += 60
    restarted = Quotas(path, limits, lambda: now)
    with pytest.raises(Limited) as blocked:
        restarted.reserve("groq", "a", 31)
    assert blocked.value.retry_seconds == 86400 - 60
    restarted.reserve("groq", "a", 30)
    with pytest.raises(Limited):
        restarted.reserve("groq", "a", 0)
    now += 86400
    restarted.reserve("groq", "a", 80)


def test_model_scope_and_interactive_reserve(tmp_path):
    quota = Quotas(
        tmp_path / "limits.db",
        {
            "groq": {"rpm": 2, "chat_reserve": 1},
            "groq/a": {"rpm": 1},
        },
    )
    quota.reserve("groq", "a", 1, background=True)
    with pytest.raises(Limited):
        quota.reserve("groq", "b", 1, background=True)
    with pytest.raises(Limited):
        quota.reserve("groq", "a", 1)
    quota.reserve("groq", "b", 1)


def test_headers_and_circuit_breaker(tmp_path):
    now = 1
    quota = Quotas(tmp_path / "q.db", {"groq": {}}, lambda: now)
    request = quota.reserve("groq", "a", 10)
    request.observe_headers(
        {"x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "1m2.5s"}
    )
    request.finish(429, {}, delay=3)
    with pytest.raises(Limited) as blocked:
        quota.reserve("groq", "b", 1)
    assert blocked.value.retry_seconds == 62.5
    now += 63
    for _ in range(3):
        quota.reserve("groq", "a", 1).finish(503, {})
    with pytest.raises(Limited):
        quota.reserve("groq", "a", 1)
    quota.reserve("groq", "b", 1)
    now += 30
    quota.reserve("groq", "a", 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("local", [True, False])
async def test_nim_real_429_blocks_stream_without_counting_a_send(
    tmp_path, respx_mock, local
):
    cfg = JarvisConfig()
    cfg.telemetry.enabled = local
    cfg.telemetry.db_path = str(tmp_path / "telemetry.db")
    cfg.intelligence.provider_limits = {"nvidia": {}}
    cfg.intelligence.quota_db = str(tmp_path / "quota.db")
    route = respx_mock.post("https://nim.test/v1/chat/completions").respond(
        429, headers={"Retry-After": "90"}
    )
    engine = NIMEngine(host="https://nim.test")
    sink = meter.acquire(cfg)
    try:
        with meter.scope(sink=sink):
            with pytest.raises(httpx.HTTPStatusError):
                engine.generate([], model="a")
            with pytest.raises(Limited) as blocked:
                _ = [s async for s in engine.stream([], model="b")]
            assert 80 < blocked.value.retry_seconds <= 90
        assert route.call_count == 1
        assert len(sink.status()["calls"]) == int(local)
    finally:
        meter.release(sink)
        engine.close()
