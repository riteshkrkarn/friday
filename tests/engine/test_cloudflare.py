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
from friday.engine.cloudflare import MODEL, WIRE_MODEL, CloudflareEngine, NeuronBudget
from friday.engine.multi import MultiEngine
from friday.engine.quotas import Limited
from friday.engine.recovery import recovery_scope
from friday.server.cloud_router import get_provider

ACCOUNT = "a" * 32
URL = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/ai/v1/chat/completions"
GROQ = "groq/openai/gpt-oss-120b"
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
    assert ai.background_model == MODEL
    assert ai.fallbacks[1].rate_limit_of == "groq"
    engine = _make_engine("cloudflare", cfg)
    assert engine.list_models() == [MODEL] and not engine.can_serve(GROQ)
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

    body = {"messages": [], "max_tokens": 1024}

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
    body = {"messages": [], "max_tokens": 1024}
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
        background_model=ai.background_model,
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
