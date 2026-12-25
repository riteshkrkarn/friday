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
    assert cfg.intelligence.provider_limits["groq"] == {
        "per_model": True,
        "rpm": 10,
        "rpd": 100,
        "tpm": 8000,
        "tpd": 200000,
        "chat_reserve": 1,
    }
    assert cfg.intelligence.provider_limits["groq/allam-2-7b"]["tpm"] == 6000
    assert "nvidia" in cfg.intelligence.provider_limits
    assert cfg.intelligence.provider_limits["cloudflare"]["neurons_per_day"] == 8000
    assert len(cfg.intelligence.fallbacks) == 13
    assert all(entry.engine != "sarvam" for entry in cfg.intelligence.fallbacks)
    assert cfg.intelligence.provider_limits["vaaya"] == {"rpm": 30, "tpd": 200000}


@pytest.mark.parametrize("field", ["rpm", "rpd", "tpm", "tpd"])
def test_per_model_windows_reuse_existing_history_and_account(tmp_path, field):
    path = tmp_path / "q.db"
    Quotas(path, {"groq": {}}).reserve("groq", "a", 1).finish(200, {})
    rule = {"per_model": True, field: 1}
    quota = Quotas(path, {"groq": rule})
    with pytest.raises(Limited):
        quota.reserve("groq", "groq/a", 1)
    quota.reserve("groq", "groq/b", 1)
    Quotas(path, {"groq": dict(rule, account="other")}).reserve("groq", "a", 1)


def test_per_model_overrides_and_chat_reserve(tmp_path):
    quota = Quotas(
        tmp_path / "q.db",
        {
            "groq": {"per_model": True, "rpm": 2, "chat_reserve": 1, "tpm": 8000},
            "groq/small": {"tpm": 6000},
        },
    )
    with pytest.raises(Limited):
        quota.reserve("groq", "small", 6001)
    quota.reserve("groq", "small", 5999, background=True)
    with pytest.raises(Limited):
        quota.reserve("groq", "small", 1, background=True)
    quota.reserve("groq", "large", 8000, background=True)
    quota.reserve("groq", "small", 1)


@pytest.mark.parametrize("status", [200, 429])
def test_per_model_cooldown_survives_restart_and_expires(tmp_path, status):
    now = 1
    path = tmp_path / "q.db"
    limits = {"groq": {"per_model": True}}
    request = Quotas(path, limits, lambda: now).reserve("groq", "a", 1)
    if status == 200:
        request.observe_headers(
            {
                "x-ratelimit-remaining-requests": "0",
                "x-ratelimit-reset-requests": "1m",
            }
        )
    request.finish(status, {}, delay=60)
    quota = Quotas(path, limits, lambda: now)
    with pytest.raises(Limited) as error:
        quota.reserve("groq", "a", 1)
    assert error.value.retry_seconds == 60
    quota.reserve("groq", "b", 1)
    now += 60
    quota.reserve("groq", "a", 1)


def test_per_model_header_slots_are_atomic_across_workers(tmp_path):
    path = tmp_path / "q.db"
    limits = {"groq": {"per_model": True}}
    quota = Quotas(path, limits)
    # Both older and newer in-flight requests on other models must be ignored.
    quota.reserve("groq", "c", 1000)
    for model in ("a", "b"):
        request = quota.reserve("groq", model, 10)
        request.observe_headers(
            {
                "x-ratelimit-remaining-requests": "1",
                "x-ratelimit-reset-requests": "14m24s",
                "x-ratelimit-remaining-tokens": "40",
                "x-ratelimit-reset-tokens": "1m",
            }
        )
        request.finish(200, {})
    quota.reserve("groq", "c", 1000)

    def try_slot(model):
        try:
            Quotas(path, limits).reserve("groq", model, 40)
        except Limited:
            return None
        return model

    with pytest.raises(Limited):
        quota.reserve("groq", "a", 41)
    with ThreadPoolExecutor(4) as pool:
        sent = list(pool.map(try_slot, "abababab"))
    assert sent.count("a") == sent.count("b") == 1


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
