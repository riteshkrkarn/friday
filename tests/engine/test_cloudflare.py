"""Offline Workers AI integration, routing, and daily budget checks."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from friday.core import ai_metering as meter
from friday.core.config import load_config
from friday.core.registry import EngineRegistry
from friday.core.types import Message, Role
from friday.engine._base import EngineConnectionError
from friday.engine._discovery import _make_engine
from friday.engine._stubs import InferenceEngine, StreamChunk
from friday.engine.cloudflare import (
    MODEL,
    WIRE_MODEL,
    CloudflareEngine,
    NeuronBudget,
    reservation_cost,
)
from friday.engine.cloudflare_models import (
    CHAT_MODELS,
    MANUAL_MODELS,
    NATIVE_TOOL_MODELS,
)
from friday.engine.multi import MultiEngine
from friday.engine.quotas import Limited
from friday.engine.recovery import recovery_scope
from friday.server.cloud_router import get_provider

ACCOUNT = "a" * 32
URL = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/v1/chat/completions"
GROQ = "groq/openai/gpt-oss-120b"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_QWEN = "groq/qwen/qwen3.8-27b"
GROQ_SMALL = "groq/openai/gpt-oss-20b"
ALLAM = "groq/allam-2-7b"
ROUTINE = "cloudflare/openai/gpt-oss-20b"
REASONING = "cloudflare/qwen/qwen3.8-27b"
EXTRACTION = "cloudflare/mistralai/mistral-small-3.1-24b-instruct"
NIM = "nvidia/sample"
MSG = [Message(role=Role.USER, content="Synthetic prompt")]
USAGE = {
    "neurons": 6.0321,
    "prompt_tokens": 42,
    "completion_tokens": 68,
    "total_tokens": 110,
}
RESPONSE = {
    "model": WIRE_MODEL,
    "choices": [{"message": {"content": "done"}, "finish_reason": "stop"}],
    "usage": USAGE,
}


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    # tests/conftest.py clears registries before every test.
    EngineRegistry.register_value("cloudflare", CloudflareEngine)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", ACCOUNT)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.setenv("CLOUDFLAREAI_API_KEY", "synthetic-workers-token")
    config = load_config(Path("configs/friday/config.toml"))
    config.intelligence.quota_db = str(tmp_path / "quotas.db")
    config.telemetry.db_path = str(tmp_path / "events.db")
    config.metricai.env_file = ""
    config.metricai.enabled = False
    return config


def spent(path):
    with sqlite3.connect(path) as db:
        return (
            db.execute("SELECT sum(used) FROM cloudflare_neurons").fetchone()[0]
            / 1_000_000
        )


def test_optional_config_and_credentials(cfg, monkeypatch):
    assert get_provider(MODEL) == "cloudflare"
    assert get_provider(WIRE_MODEL) == "cloudflare"
    assert not CloudflareEngine().health()
    ai = cfg.intelligence
    assert ai.background_model == ROUTINE
    assert ai.background_reasoning_model == REASONING
    assert ai.background_extraction_model == EXTRACTION
    assert ai.fallbacks[1].rate_limit_of == "groq"
    engine = _make_engine("cloudflare", cfg)
    assert engine.list_models() == list(CHAT_MODELS) and not engine.can_serve(GROQ)
    assert engine._budget.limit == 8_000_000_000
    monkeypatch.delenv("CLOUDFLAREAI_API_KEY")
    assert not _make_engine("cloudflare", cfg).health()
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "alternative")
    assert _make_engine("cloudflare", cfg).health()
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "../../bad")
    assert not _make_engine("cloudflare", cfg).health()
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", ACCOUNT)
    ai.provider_limits["cloudflare"]["neurons_per_day"] = 0
    assert not _make_engine("cloudflare", cfg).health()
    ai.provider_limits["cloudflare"]["neurons_per_day"] = 8001
    with pytest.raises(ValueError):
        _make_engine("cloudflare", cfg)


def test_concurrent_reserve_restart_and_utc_midnight(tmp_path):
    path = tmp_path / "q.db"
    now = [86400 * 55 - 1]

    def budget():
        return NeuronBudget(path, ACCOUNT, limit=100, clock=lambda: now[0])

    body = {"model": WIRE_MODEL, "messages": [], "max_tokens": 1024}

    def request(_):
        try:
            return budget().reserve(body)
        except Limited:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        held = [r for r in pool.map(request, range(14)) if r]
    assert len(held) == 1
    with pytest.raises(Limited) as err:
        budget().reserve(body)
    assert err.value.retry_seconds == 1
    budget().settle(held[0], {"neurons": 11.0000001})
    assert spent(path) == 11.000001
    second = budget().reserve(body)
    assert spent(path) <= 100
    now[0] += 1
    budget().reserve(body)
    budget().settle(second, {"neurons": 4})
    with pytest.raises(Limited):
        budget().reserve(body)
    # Different account, same profile.
    NeuronBudget(path, "b" * 32, limit=100, clock=lambda: now[0]).reserve(body)


@pytest.mark.parametrize(
    "usage",
    [
        {},
        None,
        {"neurons": 0},
        {"neurons": -1},
        {"neurons": "2"},
        {"neurons": float("nan")},
    ],
)
def test_unknown_usage_keeps_hold(tmp_path, usage):
    budget = NeuronBudget(tmp_path / "test.db", ACCOUNT, limit=100)
    body = {"model": WIRE_MODEL, "messages": [], "max_tokens": 1024}
    hold = budget.reserve(body)
    budget.settle(hold, usage)
    with pytest.raises(Limited):
        budget.reserve(body)


def test_tool_call_and_budget_are_independent_of_telemetry(cfg, respx_mock):
    call = {
        "function": {"name": "lookup", "arguments": "{}"},
        "id": "a",
        "type": "function",
    }
    route = respx_mock.post(URL).respond(
        200,
        json={
            **RESPONSE,
            "choices": [
                {
                    "message": {"tool_calls": [call], "content": None},
                    "finish_reason": "tool_calls",
                }
            ],
        },
    )
    engine = _make_engine("cloudflare", cfg)
    tools = [
        {
            "type": "function",
            "function": {"name": "lookup", "parameters": {"type": "object"}},
        }
    ]
    answer = engine.generate(
        MSG, model=MODEL, max_tokens=2048, tools=tools, num_ctx=1234, n=99
    )
    request = route.calls[0].request
    body = json.loads(request.content)
    assert body["tools"] == tools and body["model"] == WIRE_MODEL
    assert "num_ctx" not in body and "n" not in body
    assert request.headers["authorization"] == "Bearer synthetic-workers-token"
    assert answer["tool_calls"] == [{"id": "a", "name": "lookup", "arguments": "{}"}]
    assert spent(cfg.intelligence.quota_db) == USAGE["neurons"]
    with pytest.raises(Limited):
        engine.generate(MSG, model=MODEL, max_tokens=120000)
    assert route.call_count == 1


def sse(*frames):
    return (
        "".join(f"data: {json.dumps(frame)}\n\n" for frame in frames)
        + "data: [DONE]\n\n"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model, pieces",
    [
        ("meta/llama-4-scout-17b-16e-instruct", [17, ":", 30]),
        ("qwen/qwen2.5-coder-32b-instruct", [1, 7, ":", 3, 0]),
        ("mistralai/mistral-small-3.1-24b-instruct", [1, 7, ":", 3, 0]),
        ("mistral/mistral-7b-instruct-v0.2-lora", [1, 7, ":", 3, 0]),
    ],
)
async def test_numeric_stream_deltas_keep_zero_and_settle_usage(
    cfg, respx_mock, model, pieces
):
    engine = _make_engine("cloudflare", cfg)
    model = "cloudflare/" + model
    frames = [
        {"choices": [{"delta": {"content": part}}]}
        for part in (0, " at ", *pieces, " IST ", 0.5)
    ]
    frames.extend(
        [
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": USAGE},
        ]
    )
    respx_mock.post(URL).respond(200, text=sse(*frames))
    chunks = [c async for c in engine.stream_full(MSG, model=model)]
    assert chunks[-1].finish_reason == "stop" and chunks[-1].usage == USAGE
    assert "".join(c.content for c in chunks[:-1]) == "0 at 17:30 IST 0.5"
    tokens = [t async for t in engine.stream(MSG, model=model)]
    assert "".join(tokens) == "0 at 17:30 IST 0.5"
    assert spent(cfg.intelligence.quota_db) == 2 * USAGE["neurons"]


@pytest.mark.asyncio
async def test_stream_preserves_tool_arguments_and_rejects_invalid_text(
    cfg, respx_mock
):
    engine = _make_engine("cloudflare", cfg)
    call = {"index": 0, "function": {"arguments": '{"time":0}'}}
    result = sse(
        {"choices": [{"delta": {"content": None, "tool_calls": [call]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": USAGE},
    )
    route = respx_mock.post(URL).respond(200, text=result)
    chunks = [c async for c in engine.stream_full(MSG, model=MODEL)]
    assert chunks[0].tool_calls == [call]
    route.respond(200, text=sse({"choices": [{"delta": {"content": False}}]}))
    with pytest.raises(EngineConnectionError, match="text delta"):
        await anext(engine.stream(MSG, model=MODEL))
    assert spent(cfg.intelligence.quota_db) > USAGE["neurons"]


@pytest.mark.asyncio
async def test_streaming_usage_and_early_close(cfg, respx_mock):
    result = sse(
        {"choices": [{"delta": {"reasoning": "private"}}]},
        {"choices": [{"delta": {"content": "visible"}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]},
        {"choices": [], "usage": USAGE},
    )
    route = respx_mock.post(URL).respond(200, text=result)
    engine = _make_engine("cloudflare", cfg)
    chunks = [c async for c in engine.stream_full(MSG, model=MODEL)]
    assert (
        len(chunks) == 2 and chunks[0].content == "visible" and chunks[1].usage == USAGE
    )
    assert json.loads(route.calls[0].request.content)["stream_options"]["include_usage"]
    assert spent(cfg.intelligence.quota_db) == USAGE["neurons"]
    stream = engine.stream(MSG, model=MODEL)
    assert await anext(stream) == "visible"
    await stream.aclose()
    assert spent(cfg.intelligence.quota_db) > 2 * USAGE["neurons"]


class TestEngine(InferenceEngine):
    __test__ = False

    def __init__(self, name):
        self.name = name
        self.calls = 0
        self.failure = None
        self.partial = False

    def list_models(self):
        return [self.name]

    def health(self):
        return True

    def generate(self, messages, *, model, **kwargs):
        self.calls += 1
        if self.failure:
            raise self.failure
        return {"content": self.name, "usage": {}}

    async def stream(self, messages, *, model, **kwargs):
        if self.partial:
            yield "partial"
        yield self.generate(messages, model=model)["content"]

    async def stream_full(self, messages, *, model, **kwargs):
        async for text in self.stream(messages, model=model):
            yield StreamChunk(content=text)


@pytest.fixture
def router(cfg):
    ai = cfg.intelligence
    groq = TestEngine(GROQ)
    cf = TestEngine(MODEL)
    nim = TestEngine(NIM)
    multi = MultiEngine(
        [("cloud", groq), ("cloudflare", cf), ("nim", nim)],
        fallbacks=[(GROQ, "cloud"), (MODEL, "cloudflare"), (NIM, "nim")],
        # Preserve compatibility with profiles sharing one 429/background route.
        background_model=MODEL,
        rate_limit_only={
            entry.model: entry.rate_limit_of
            for entry in ai.fallbacks
            if entry.rate_limit_of
        },
    )
    return multi, groq, cf, nim


def test_foreground_background_and_explicit_model(router):
    multi, groq, cf, nim = router

    def ask(model=GROQ):
        return multi.generate(MSG, model=model)["model"]

    assert ask() == GROQ
    with meter.background():
        assert ask() == MODEL
        assert ask(NIM) == NIM
        with pytest.raises(ValueError):
            ask("local/private")
    assert ask() == GROQ
    groq.failure = EngineConnectionError("unavailable")
    assert ask() == NIM
    assert cf.calls == 1
    groq.failure = ValueError("bad input")
    with pytest.raises(ValueError):
        ask()


@pytest.mark.parametrize(
    "error",
    [
        Limited(60),
        httpx.HTTPStatusError(
            "rate limited",
            request=httpx.Request("POST", "https://groq.invalid"),
            response=httpx.Response(429),
        ),
    ],
)
def test_groq_limit_switches_once_per_agent_run(router, error):
    multi, groq, cf, nim = router
    groq.failure = error
    with recovery_scope():
        for _ in range(2):
            assert multi.generate(MSG, model=GROQ)["model"] == MODEL
    assert groq.calls == 1 and cf.calls == 2 and nim.calls == 0
    groq.failure = None
    assert multi.generate(MSG, model=GROQ)["model"] == GROQ


def test_local_cap_falls_through_without_spending(cfg, respx_mock):
    cfg.intelligence.provider_limits["cloudflare"]["neurons_per_day"] = 1
    cf = _make_engine("cloudflare", cfg)
    groq = TestEngine(GROQ)
    nim = TestEngine(NIM)
    multi = MultiEngine(
        [("cloud", groq), ("cloudflare", cf), ("nim", nim)],
        fallbacks=[(GROQ, "cloud"), (MODEL, "cloudflare"), (NIM, "nim")],
        background_model=MODEL,
        rate_limit_only={MODEL: "groq"},
    )
    with meter.background():
        assert multi.generate(MSG, model=GROQ)["model"] == GROQ
    groq.failure = Limited(30)
    assert multi.generate(MSG, model=GROQ)["model"] == NIM
    assert not respx_mock.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["stream", "stream_full"])
async def test_switch_only_before_stream_output(router, method):
    multi, groq, cf, nim = router
    groq.failure = Limited(10)

    async def read():
        return [
            getattr(x, "content", x)
            async for x in getattr(multi, method)(MSG, model=GROQ)
        ]

    assert await read() == [MODEL]
    with meter.background():
        assert await read() == [MODEL]
    groq.partial = True
    with pytest.raises(Limited):
        await read()
    assert cf.calls == 2 and not nim.calls


def test_research_prefers_background_and_unwinds_context(router):
    from friday.agents.research_loop import ResearchAgent

    multi, groq, cf, _ = router
    agent = ResearchAgent(multi, object(), model=GROQ, available_sources=[])
    assert agent.run("Find a fictional event").answer == MODEL
    assert not meter.is_background()
    assert multi.generate(MSG, model=GROQ)["model"] == GROQ
    assert (groq.calls, cf.calls) == (1, 1)


def test_duplicate_proxy_cannot_shadow_configured_provider():
    groq, proxy = TestEngine(GROQ), TestEngine(GROQ)
    multi = MultiEngine(
        [("cloud", groq), ("litellm", proxy)], fallbacks=[(GROQ, "cloud")]
    )
    multi.generate(MSG, model=GROQ)
    assert (groq.calls, proxy.calls) == (1, 0)


@pytest.fixture
def groq_router(cfg, monkeypatch):
    from friday.engine.cloud import CloudEngine

    monkeypatch.setenv("GROQ_API_KEY", "synthetic-groq-key")
    monkeypatch.setenv("FRIDAY_METRICAI_ENABLED", "false")
    cfg.telemetry.enabled = False
    ai = cfg.intelligence
    nim = TestEngine(ai.fallbacks[2].model)
    cf = _make_engine("cloudflare", cfg)
    multi = MultiEngine(
        [("cloud", CloudEngine()), ("cloudflare", cf), ("nim", nim)],
        fallbacks=[(e.model, e.engine) for e in ai.fallbacks],
        rate_limit_only={
            e.model: e.rate_limit_of for e in ai.fallbacks if e.rate_limit_of
        },
    )
    sink = meter.acquire(cfg)
    try:
        with meter.scope(sink=sink):
            yield multi, sink.quotas
    finally:
        meter.release(sink)
        multi.close()


def test_groq_429_uses_other_model_then_respects_both_cooldowns(
    groq_router, respx_mock
):
    multi, _ = groq_router
    route = respx_mock.post(GROQ_URL).mock(
        side_effect=[
            httpx.Response(
                429, json={"error": {"message": "slow"}}, headers={"retry-after": "90"}
            ),
            httpx.Response(
                200,
                json=RESPONSE,
                headers={
                    "x-ratelimit-remaining-requests": "0",
                    "x-ratelimit-reset-requests": "14m24s",
                },
            ),
            httpx.Response(200, json=RESPONSE),
        ]
    )
    with recovery_scope():
        assert multi.generate(MSG, model=GROQ)["model"] == GROQ_QWEN
        # A successful retry spent the recovery budget. Local refusals
        # still allow the next normal tool step to find a usable model.
        assert multi.generate(MSG, model=GROQ)["model"] == GROQ_SMALL
    assert [json.loads(c.request.content)["model"] for c in route.calls] == [
        m.removeprefix("groq/") for m in (GROQ, GROQ_QWEN, GROQ_SMALL)
    ]


def test_two_remote_groq_limits_stop_at_one_retry(groq_router, respx_mock):
    from openai import RateLimitError

    multi, _ = groq_router
    route = respx_mock.post(GROQ_URL).respond(
        429, json={"error": {"message": "slow"}}, headers={"retry-after": "90"}
    )
    with pytest.raises(RateLimitError):
        multi.generate(MSG, model=GROQ)
    assert route.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["stream", "stream_full"])
async def test_groq_stream_skips_two_local_limits_then_uses_cloudflare(
    groq_router, respx_mock, method
):
    multi, quotas = groq_router
    for model in (GROQ, GROQ_QWEN):
        quotas.reserve("groq", model, 1).finish(429, {}, delay=90)
    frame = sse({"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]})
    route = respx_mock.post(GROQ_URL).respond(
        200,
        text=frame,
        headers={
            "content-type": "text/event-stream",
            "x-ratelimit-remaining-tokens": "0",
            "x-ratelimit-reset-tokens": "1m",
        },
    )
    cf = respx_mock.post(URL).respond(200, text=frame)
    for expected in (GROQ_SMALL, MODEL):
        chunks = [c async for c in getattr(multi, method)(MSG, model=GROQ)]
        assert getattr(chunks[0], "content", chunks[0]) == "ok"
        assert multi.active_model() == expected
    assert route.call_count == cf.call_count == 1
    assert json.loads(route.calls[0].request.content)["model"] == "openai/gpt-oss-20b"


def test_after_cloudflare_cap_allam_only_receives_text(groq_router, cfg, respx_mock):
    multi, quotas = groq_router
    for model in (GROQ, GROQ_QWEN, GROQ_SMALL):
        quotas.reserve("groq", model, 1).finish(429, {}, delay=90)
    cf = multi._engine_for(MODEL)
    hold = cf._budget.reserve({"model": WIRE_MODEL, "messages": [], "max_tokens": 1})
    cf._budget.settle(hold, {"neurons": 8000})
    route = respx_mock.post(GROQ_URL).respond(200, json=RESPONSE)
    assert multi.generate(MSG, model=GROQ)["model"] == ALLAM
    result = multi.generate(MSG, model=GROQ, tools=[{"type": "function"}])
    assert result["model"] == cfg.intelligence.fallbacks[2].model
    assert route.call_count == 1
    assert json.loads(route.calls[0].request.content)["model"] == "allam-2-7b"
    assert spent(cfg.intelligence.quota_db) == 8000


def test_real_groq_adapter_429_then_local_cooldown(cfg, monkeypatch, respx_mock):
    from friday.engine.cloud import CloudEngine

    monkeypatch.setenv("GROQ_API_KEY", "synthetic-groq-key")
    groq = CloudEngine()
    cf = _make_engine("cloudflare", cfg)
    multi = MultiEngine(
        [("cloud", groq), ("cloudflare", cf)],
        fallbacks=[(GROQ, "cloud"), (MODEL, "cloudflare")],
        background_model=MODEL,
        rate_limit_only={MODEL: "groq"},
    )
    primary = respx_mock.post(
        "https://api.groq.com/openai/v1/chat/completions"
    ).respond(
        429, json={"error": {"message": "slow down"}}, headers={"retry-after": "90"}
    )
    fallback = respx_mock.post(URL).respond(200, json=RESPONSE)
    cfg.telemetry.enabled = True
    cfg.telemetry.ai_usage = True
    sink = meter.acquire(cfg)
    try:
        with meter.scope(sink=sink):
            for _ in range(2):
                result = multi.generate(MSG, model=GROQ, num_ctx=4096, tools=None)
                assert result["model"] == MODEL and result["content"] == "done"
        assert primary.call_count == 1 and fallback.call_count == 2
        assert spent(cfg.intelligence.quota_db) == 2 * USAGE["neurons"]
        calls = sink.status()["calls"]
        assert sum(c["provider"] == "cloudflare" for c in calls) == 2
        assert all(
            c["model"] == "openai/gpt-oss-120b"
            for c in calls
            if c["provider"] == "cloudflare"
        )
        assert "synthetic-workers-token" not in str(calls) and ACCOUNT not in str(calls)
    finally:
        meter.release(sink)
        multi.close()


def test_cloudflare_rejection_and_no_usage_are_conservative(cfg, respx_mock):
    engine = _make_engine("cloudflare", cfg)
    respx_mock.post(URL).respond(429, json={"errors": [{"code": 3036}]})
    with pytest.raises(EngineConnectionError) as err:
        engine.generate(MSG, model=MODEL)
    assert err.value.status_code == 429
    assert ACCOUNT not in str(err.value)
    assert spent(cfg.intelligence.quota_db) > 0


@pytest.mark.parametrize("model", CHAT_MODELS)
def test_manual_model_request_and_native_capabilities(cfg, respx_mock, model):
    from friday.agents.native_openhands import _NATIVE_TOOL_MODELS

    engine = _make_engine("cloudflare", cfg)
    wire = model.replace("cloudflare/", "@cf/", 1)
    route = respx_mock.post(URL).respond(200, json={**RESPONSE, "model": wire})
    tools = [{"type": "function", "function": {"name": "lookup"}}]
    result = engine.generate(
        MSG, model=model, tools=tools, tool_choice="auto", reasoning_effort="high"
    )
    assert result["model"] == model
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == wire
    assert ("tools" in body) == ("tool_choice" in body) == (model in NATIVE_TOOL_MODELS)
    assert (model in _NATIVE_TOOL_MODELS) == (model in NATIVE_TOOL_MODELS)
    assert ("reasoning_effort" in body) == model.startswith(
        "cloudflare/openai/gpt-oss-"
    )
    assert spent(cfg.intelligence.quota_db) == USAGE["neurons"]


def test_shared_allowance_and_model_specific_reservations(cfg, respx_mock):
    cheap = "cloudflare/ibm-granite/granite-4.0-h-micro"
    expensive = "cloudflare/meta/llama-3.3-70b-instruct-fp8-fast"
    cfg.intelligence.provider_limits["cloudflare"]["neurons_per_day"] = 100
    cf = _make_engine("cloudflare", cfg)
    # Without usage the first request retains ~12 Neurons, so the GPT-OSS
    # request (~93) is rejected even though it fits an empty budget.
    route = respx_mock.post(URL).respond(200, json={**RESPONSE, "usage": {}})
    cf.generate(MSG, model=cheap)
    payload = json.loads(route.calls[0].request.content)
    size = len(json.dumps(payload).encode()) + 512 + 32
    assert reservation_cost(payload) == size * 1542 + 1024 * 10158
    with pytest.raises(Limited):
        _make_engine("cloudflare", cfg).generate(MSG, model=MODEL)
    with pytest.raises(Limited):
        cf.generate(MSG, model=expensive)
    assert route.call_count == 1


def test_ineligible_requests_never_reserve_or_send(cfg, respx_mock):
    engine = _make_engine("cloudflare", cfg)
    for model in ("cloudflare/zai-org/glm-5.3", "cloudflare/unknown", WIRE_MODEL):
        with pytest.raises(EngineConnectionError):
            engine.generate(MSG, model=model)
    with pytest.raises(ValueError, match="Unknown"):
        reservation_cost({"model": "@cf/unknown"})
    with pytest.raises(ValueError, match="native tool"):
        engine.generate(
            MSG,
            model="cloudflare/qwen/qwen2.5-coder-32b-instruct",
            tools=[{}],
            tool_choice="required",
        )
    assert not respx_mock.calls
    assert not Path(cfg.intelligence.quota_db).exists()


def test_manual_models_never_enter_automatic_routes(cfg):
    from friday.agents.executor import _available_tick_models

    cf = _make_engine("cloudflare", cfg)
    alt = "cloudflare/openai/gpt-oss-20b"
    multi = MultiEngine(
        [("cloud", TestEngine(GROQ)), ("cloudflare", cf), ("litellm", TestEngine(alt))],
        fallbacks=[(entry.model, entry.engine) for entry in cfg.intelligence.fallbacks],
        background_model=MODEL,
    )
    assert len(CHAT_MODELS) == 14 and len(NATIVE_TOOL_MODELS) == 10
    assert not MANUAL_MODELS.intersection(_available_tick_models(multi, GROQ))
    assert _available_tick_models(multi, alt)[0] == alt
    assert not any(multi.uses_fallbacks(model) for model in MANUAL_MODELS)
    assert multi._routes(alt, background=True) == [(alt, cf)]


def test_explicit_cloudflare_stream_and_picker(cfg, respx_mock):
    from fastapi.testclient import TestClient

    from friday.server.app import create_app

    cf = _make_engine("cloudflare", cfg)
    multi = MultiEngine([("cloudflare", cf)], fallbacks=[(MODEL, "cloudflare")])
    alt = "cloudflare/zai-org/glm-4.7-flash"
    stream = sse(
        {
            "choices": [
                {"delta": {"content": "correct provider"}, "finish_reason": "stop"}
            ]
        },
        {"choices": [], "usage": USAGE},
    )
    route = respx_mock.post(URL).respond(200, text=stream)
    with TestClient(create_app(multi, MODEL)) as client:
        models = client.get("/v1/models").json()["data"]
        assert {m["id"] for m in models if m["owned_by"] == "cloudflare"} == set(
            CHAT_MODELS
        )
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": alt,
                "stream": True,
                "messages": [{"role": "user", "content": "Synthetic prompt"}],
            },
        )
    assert "correct provider" in response.text
    assert (
        json.loads(route.calls[0].request.content)["model"]
        == "@cf/zai-org/glm-4.7-flash"
    )
    assert spent(cfg.intelligence.quota_db) == USAGE["neurons"]


@pytest.fixture
def task_router(cfg):
    ai = cfg.intelligence
    groq, nim = TestEngine(GROQ), TestEngine(ai.fallbacks[2].model)
    cf = _make_engine("cloudflare", cfg)
    multi = MultiEngine(
        [("cloud", groq), ("cloudflare", cf), ("nim", nim)],
        fallbacks=[(entry.model, entry.engine) for entry in ai.fallbacks],
        background_model=ai.background_model,
        background_reasoning_model=ai.background_reasoning_model,
        background_extraction_model=ai.background_extraction_model,
        rate_limit_only={
            e.model: e.rate_limit_of for e in ai.fallbacks if e.rate_limit_of
        },
    )
    return multi, groq, nim


def test_task_routes_do_not_leak_into_chat_or_other_model_choices(
    task_router, respx_mock
):
    multi, groq, nim = task_router
    route = respx_mock.post(URL).respond(200, json=RESPONSE)
    assert multi.generate(MSG, model=GROQ)["model"] == GROQ
    with meter.background():
        assert multi.generate(MSG, model=GROQ)["model"] == ROUTINE
        with meter.background("reasoning"):
            assert multi.generate(MSG, model=GROQ)["model"] == REASONING
            assert multi.generate(MSG, model=nim.name)["model"] == nim.name
            assert multi.generate(MSG, model=ROUTINE)["model"] == ROUTINE
        assert multi.generate(MSG, model=GROQ)["model"] == ROUTINE
    assert meter.background_task() is None
    groq.failure = Limited(30)
    assert multi.generate(MSG, model=GROQ)["model"] == MODEL
    groq.failure = EngineConnectionError("offline")
    assert multi.generate(MSG, model=GROQ)["model"] == nim.name
    assert nim.calls == 2
    assert [json.loads(c.request.content)["model"] for c in route.calls] == [
        name.replace("cloudflare/", "@cf/", 1)
        for name in [ROUTINE, REASONING, ROUTINE, ROUTINE, MODEL]
    ]


@pytest.mark.parametrize(
    "query, expected",
    [
        ("Find hackathons in my inbox and extract the deadlines.", ROUTINE),
        ("Summarize the latest 30 emails about the event.", ROUTINE),
        ("Maximize points for these applications within 90 minutes.", REASONING),
    ],
)
def test_research_selects_by_original_request(task_router, respx_mock, query, expected):
    from friday.agents.research_loop import ResearchAgent

    multi, groq, _ = task_router
    route = respx_mock.post(URL).respond(200, json=RESPONSE)
    agent = ResearchAgent(multi, object(), model=GROQ, available_sources=[])
    assert agent.run(query).answer == "done"
    assert multi.active_model() == expected
    assert json.loads(route.calls[0].request.content)["tools"]
    assert not meter.is_background() and groq.calls == 0


def test_legacy_facts_use_routine_model(task_router, respx_mock):
    from friday.memory.extractor import FactExtractor

    multi, _, _ = task_router
    answer = {"message": {"content": '["Prefers remote events."]'}}
    respx_mock.post(URL).respond(200, json={**RESPONSE, "choices": [answer]})
    facts = FactExtractor(multi, GROQ).extract("I prefer remote events.")
    assert facts == ["Prefers remote events."]
    assert multi.active_model() == ROUTINE


def test_task_api_failure_gets_only_one_remote_recovery(task_router, respx_mock):
    multi, groq, nim = task_router
    route = respx_mock.post(URL).respond(503, json={"error": "busy"})
    with meter.background("reasoning"), pytest.raises(EngineConnectionError):
        multi.generate(MSG, model=GROQ)
    assert route.call_count == 2
    assert groq.calls == nim.calls == 0


def test_workers_rate_limit_switches_to_independent_provider(task_router, respx_mock):
    multi, groq, _ = task_router
    route = respx_mock.post(URL).respond(429, json={"error": "busy"})
    with meter.background("reasoning"):
        assert multi.generate(MSG, model=GROQ)["model"] == GROQ
    assert route.call_count == groq.calls == 1


@pytest.mark.parametrize(
    "changes, reason, expected",
    [
        ({}, "stop", "llm"),
        ({"due_date": "2027-02-30"}, "stop", "heuristic"),
        ({"item_type": "unexpected"}, "stop", "heuristic"),
        ({"notes": {"tool": "send"}}, "stop", "heuristic"),
        ({"title": ""}, "stop", "heuristic"),
        ({"extra": True}, "stop", "heuristic"),
        ({}, "length", "heuristic"),
    ],
)
def test_quick_capture_validates_mistral_before_use(
    task_router, respx_mock, changes, reason, expected
):
    from friday.capture.quick_capture import extract_item_fields

    multi, _, _ = task_router
    data = {"title": "Demo", "due_date": "2027-02-12", "item_type": "task", "notes": ""}
    content = "```json\n" + json.dumps({**data, **changes}) + "\n```"
    answer = {"message": {"content": content}, "finish_reason": reason}
    route = respx_mock.post(URL).respond(200, json={**RESPONSE, "choices": [answer]})
    fields, method = extract_item_fields("Schedule my demo", engine=multi, model=GROQ)
    assert method == expected
    assert multi.active_model() == EXTRACTION
    assert not meter.is_background() and route.call_count == 1
    if expected == "llm":
        assert fields == data
    else:
        assert fields["title"] == "Schedule my demo" and fields["due_date"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["stream", "stream_full"])
async def test_task_stream_uses_correct_model_and_same_ledger(
    task_router, cfg, respx_mock, method
):
    multi, _, _ = task_router
    frames = sse(
        {"choices": [{"delta": {"content": 0}, "finish_reason": "stop"}]},
        {"choices": [], "usage": USAGE},
    )
    route = respx_mock.post(URL).respond(200, text=frames)
    for role, selected in [("routine", ROUTINE), ("reasoning", REASONING)]:
        with meter.background(role):
            chunks = [c async for c in getattr(multi, method)(MSG, model=GROQ)]
            assert getattr(chunks[0], "content", chunks[0]) == "0"
            assert multi.active_model() == selected
    assert (
        route.call_count == 2
        and spent(cfg.intelligence.quota_db) == 2 * USAGE["neurons"]
    )


def test_shared_cap_skips_expensive_task_model_then_reaches_groq(
    cfg, task_router, respx_mock
):
    multi, groq, nim = task_router
    route = respx_mock.post(URL).respond(200, json=RESPONSE)
    # Preload today's ledger to leave just enough room for the 20B request.
    cf = multi._engine_for(ROUTINE)
    hold = cf._budget.reserve({"model": WIRE_MODEL, "messages": [], "max_tokens": 1})
    cf._budget.settle(hold, {"neurons": 7955})
    with meter.background("reasoning"):
        assert multi.generate(MSG, model=GROQ)["model"] == ROUTINE
        assert multi.generate(MSG, model=GROQ)["model"] == GROQ
        groq.failure = Limited(60)
        assert multi.generate(MSG, model=GROQ)["model"] == nim.name
    assert route.call_count == 1 and groq.calls == 2 and nim.calls == 1
    assert spent(cfg.intelligence.quota_db) == 7955 + USAGE["neurons"]
