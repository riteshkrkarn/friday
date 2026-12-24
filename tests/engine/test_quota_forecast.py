"""Use reported headroom to avoid requests likely to hit a rate limit."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import httpx
import pytest

from friday.core import ai_metering as meter
from friday.engine.quotas import Limited, Quotas
from friday.telemetry.ai_usage import UsageMonitor


def headers(tokens="40", reset="30s"):
    return {
        "x-ratelimit-remaining-tokens": tokens,
        "x-ratelimit-reset-tokens": reset,
    }


def test_forecast_is_shared_and_reconciles_actual_usage(tmp_path):
    now = 100
    path = tmp_path / "q.db"
    quota = Quotas(path, {"groq": {}}, lambda: now)
    first = quota.reserve("groq", "a", 300)
    first.observe_headers(headers())
    first.finish(200, {"input_tokens": 100, "output_tokens": 20})
    other = Quotas(path, {"groq": {}}, lambda: now)
    pending = other.reserve("groq", "b", 35)
    with pytest.raises(Limited) as error:
        quota.reserve("groq", "a", 6)
    assert error.value.retry_seconds == 30
    pending.finish(200, {"input_tokens": 12, "output_tokens": 3}, cached=5)
    quota.reserve("groq", "a", 30)
    with pytest.raises(Limited):
        other.reserve("groq", "a", 1)
    now += 30
    other.reserve("groq", "a", 300)


def test_last_request_header_slot_is_atomic_and_account_scoped(tmp_path):
    path = tmp_path / "q.db"
    quota = Quotas(path, {"groq": {}, "nvidia": {}})
    first = quota.reserve("groq", "a", 1)
    first.observe_headers(
        {"x-ratelimit-remaining-requests": "1", "x-ratelimit-reset-requests": "2m"}
    )
    first.finish(200, {})

    def worker(_):
        try:
            quota.reserve("groq", "a", 1)
        except Limited:
            return 0
        return 1

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(worker, range(6))) == 1
    quota.reserve("nvidia", "b", 1)
    Quotas(path, {"groq": {"account": "other"}}).reserve("groq", "a", 1)


def test_late_response_cannot_restore_older_balance(tmp_path):
    quota = Quotas(tmp_path / "q.db", {"groq": {}})
    earlier = quota.reserve("groq", "a", 10)
    latest = quota.reserve("groq", "a", 10)
    latest.observe_headers(headers())
    latest.finish(200, {})
    earlier.observe_headers(headers("1000"))
    earlier.finish(200, {})
    quota.reserve("groq", "a", 30)
    with pytest.raises(Limited):
        quota.reserve("groq", "a", 1)


def test_stale_stream_headers_do_not_restart_window(tmp_path):
    now = 10
    quota = Quotas(tmp_path / "q.db", {"nvidia": {}}, lambda: now)
    first = quota.reserve("nvidia", "a", 10)
    first.observe_headers(headers("1", "1s200ms"))
    now += 2
    first.finish(200, {})
    quota.reserve("nvidia", "a", 200)


@pytest.mark.parametrize(
    "value,reset", [("1", ""), ("1", "bad"), ("1", "2d"), ("?", "1m"), ("-1", "1m")]
)
def test_ignore_unusable_forecasts_without_weakening_limits(tmp_path, value, reset):
    quota = Quotas(tmp_path / "q.db", {"groq": {"rpm": 2}})
    first = quota.reserve("groq", "a", 10)
    first.observe_headers(headers(value, reset))
    first.finish(200, {})
    quota.reserve("groq", "a", 100)
    with pytest.raises(Limited):
        quota.reserve("groq", "a", 1)


@pytest.mark.parametrize("provider", ["groq", "nvidia"])
def test_estimated_input_and_output_cap_checked_before_send(tmp_path, provider):
    sink = UsageMonitor(tmp_path / "usage.db")
    sink.quotas = Quotas(tmp_path / "q.db", {provider: {}}, lambda: 100)
    send = Mock(return_value=httpx.Response(200, headers=headers(), json={}))
    payload = {"messages": [{"role": "user", "content": "Hello"}], "max_tokens": 32}
    try:
        with meter.scope(sink=sink):
            meter.post(provider, "a", send, json=payload)
            with pytest.raises(Limited):
                meter.post(provider, "a", send, json=payload)
        send.assert_called_once()
        assert len(sink.status()["calls"]) == 1
    finally:
        sink.close()
