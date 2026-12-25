"""Offline Vaaya Chat, privacy, routing and quota integration."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core import ai_metering as meter
from friday.core.config import load_config
from friday.core.registry import EngineRegistry
from friday.core.types import Message, Role, ToolResult
from friday.engine._base import EngineConnectionError
from friday.engine._discovery import _make_engine
from friday.engine.context_budget import plan
from friday.engine.multi import MultiEngine
from friday.engine.quotas import Limited, Quotas
from friday.engine.recovery import recovery_scope
from friday.engine.vaaya import CHAT_MODELS, CONTEXTS, PRIMARY, SMALL, VaayaEngine
from friday.engine.vaaya_privacy import mark_public, public_question
from friday.server.app import create_app
from friday.server.cloud_router import get_provider
from friday.server.quota_status import quota_snapshot
from friday.tools.web_search import WebSearchTool

URL = "https://vaaya.ai/api/llm/v1/chat/completions"
QUESTION = "Why does it rain?"
MSG = mark_public([Message(Role.USER, QUESTION)], QUESTION)
USAGE = dict(prompt_tokens=33, completion_tokens=9, total_tokens=42)
CHOICE = dict(message=dict(content="Condensation"), finish_reason="stop")
BODY = dict(model="upstream-name", choices=[CHOICE], usage=USAGE)
STREAM = (
    'data: {"choices":[{"delta":{"content":"rain"},"finish_reason":"stop"}]}\n\n'
    'data: {"choices":[],"usage":' + json.dumps(USAGE) + "}\n\ndata: [DONE]\n\n"
)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("VAAYA_API_KEY", "synthetic-vaaya")
    EngineRegistry.register_value("vaaya", VaayaEngine)
    config = load_config(Path("configs/friday/config.toml"))
    config.intelligence.quota_db = str(tmp_path / "quotas.db")
    config.telemetry.db_path = str(tmp_path / "stats.db")
    config.metricai.env_file = ""
    config.metricai.enabled = config.telemetry.enabled = False
    config.capture.enabled = config.reminders.enabled = False
    return config


def snapshot(cfg, engine):
    return quota_snapshot(engine._local.quotas, cfg.intelligence, engine)["vaaya"]


def test_discovery_allowlist_and_fail_closed(cfg, monkeypatch, respx_mock):
    engine = _make_engine("vaaya", cfg)
    assert engine.list_models() == list(CHAT_MODELS)
    assert [f.model for f in cfg.intelligence.fallbacks if f.engine == "vaaya"] == list(
        CHAT_MODELS
    )
    for model in CHAT_MODELS:
        assert get_provider(model) == "vaaya"
        assert plan(model, 1024).window == CONTEXTS[model]
    for model in (PRIMARY.removesuffix(":free"), "vaaya/fake:free", "vaaya/free"):
        with pytest.raises(EngineConnectionError):
            engine.generate(MSG, model=model)
    with pytest.raises(ValueError):
        engine.generate(MSG, model=PRIMARY, max_tokens=16385)
    assert not respx_mock.calls
    assert not VaayaEngine().health()
    proxy = MagicMock()
    proxy.list_models.return_value = [PRIMARY]
    assert not MultiEngine([("litellm", proxy)]).list_models()
    rule = cfg.intelligence.provider_limits["vaaya"]
    for field in ("rpm", "tpd"):
        old = rule[field]
        rule[field] = 0
        assert not _make_engine("vaaya", cfg).health()
        rule[field] = old + 1
        with pytest.raises(ValueError, match="free limits"):
            _make_engine("vaaya", cfg)
        rule[field] = old
    monkeypatch.delenv("VAAYA_API_KEY")
    assert not _make_engine("vaaya", cfg).list_models()
    assert not snapshot(cfg, engine)["enabled"]


def test_exact_free_ids_shared_quota_and_public_projection(cfg, respx_mock):
    cfg.intelligence.provider_limits["vaaya"]["rpm"] = 4
    engine = _make_engine("vaaya", cfg)
    route = respx_mock.post(URL).respond(200, json=BODY)
    messages = mark_public(
        [Message(Role.SYSTEM, "confidential-identity"), Message(Role.USER, QUESTION)],
        QUESTION,
        web=True,
    )
    for model in CHAT_MODELS:
        result = engine.generate(
            messages,
            model=model,
            tools=[{"private-schema": True}],
            response_format={"secret": "private-schema"},
            n=10,
            max_completion_tokens=1,
        )
        assert result["model"] == model and result["cost_usd"] == 0
        req = route.calls.last.request
        assert req.headers["authorization"] == "Bearer synthetic-vaaya"
        payload = json.loads(req.content)
        assert payload["model"] == model.removeprefix("vaaya/")
        assert "n" not in payload and "max_completion_tokens" not in payload
        assert b"confidential-identity" not in req.content
        assert b"private-schema" not in req.content
        assert payload["tools"][0]["function"]["name"] == "web_search"
    with pytest.raises(Limited):
        engine.generate(MSG, model=SMALL)
    data = snapshot(cfg, engine)
    assert data["shared"]["tpd"]["remaining"] == 200000 - 4 * 42
    assert data["shared"]["rpm"]["remaining"] == 0
    assert all(m["metrics"]["tpd"]["used"] == 42 for m in data["models"])
    assert all(m["role"] == "Fallback" for m in data["models"])
    assert "synthetic-vaaya" not in json.dumps(data)
    assert route.call_count == 4


def test_atomic_shared_limit_and_midnight_ist(cfg):
    now = 66599  # 18:29:59 UTC
    ai = cfg.intelligence
    quotas = Quotas(ai.quota_db, {"vaaya": {"tpd": 100, "rpm": 3}}, clock=lambda: now)

    def reserve(model):
        try:
            quotas.reserve("vaaya", model, 50)
            return True
        except Limited as exc:
            assert exc.retry_seconds == 1
            return False

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(reserve, CHAT_MODELS)) == 2
    assert quotas.token_headroom("vaaya", SMALL) == 0
    now += 1
    assert quotas.token_headroom("vaaya", PRIMARY) == 100
    quotas.reserve("vaaya", PRIMARY, 45)
    assert quotas.token_headroom("vaaya", SMALL) == 55
    with pytest.raises(Limited) as exc:
        quotas.reserve("vaaya", SMALL, 5)
    assert exc.value.retry_seconds == 59
    shared = quota_snapshot(quotas, ai, None)["vaaya"]["shared"]
    assert shared["rpm"]["used"] == 3
    assert shared["tpd"]["used"] == 45
    assert shared["tpd"]["reset_at"] == now + 86400


def test_provider_refusal_cools_every_model(cfg, respx_mock):
    engine = _make_engine("vaaya", cfg)
    route = respx_mock.post(URL).respond(429, headers={"Retry-After": "55"})
    with pytest.raises(EngineConnectionError, match="HTTP 429"):
        engine.generate(MSG, model=PRIMARY)
    with pytest.raises(Limited) as exc:
        engine.generate(MSG, model=SMALL)
    assert 50 < exc.value.retry_seconds <= 55
    assert snapshot(cfg, engine)["shared"]["tpd"]["used"] == 0
    assert route.call_count == 1


@pytest.mark.asyncio
async def test_stream_holds_on_interrupt_and_settles_on_usage(cfg, respx_mock):
    engine = _make_engine("vaaya", cfg)
    route = respx_mock.post(URL).respond(200, text=STREAM)
    chunks = [c async for c in engine.stream_full(MSG, model=SMALL)]
    assert chunks[0].content == "rain" and chunks[-1].usage == USAGE
    assert snapshot(cfg, engine)["shared"]["tpd"]["used"] == 42
    assert json.loads(route.calls.last.request.content)["stream_options"][
        "include_usage"
    ]
    stream = engine.stream(MSG, model=PRIMARY)
    assert await anext(stream) == "rain"
    await stream.aclose()
    assert snapshot(cfg, engine)["shared"]["tpd"]["used"] > 42 + 1024


@pytest.fixture
def router(cfg):
    ai = cfg.intelligence
    groq, nim, cf = MagicMock(), MagicMock(), MagicMock()
    for key, mock in (("cloud", groq), ("nim", nim), ("cloudflare", cf)):
        names = [e.model for e in ai.fallbacks if e.engine == key]
        mock.list_models.return_value = names
        mock.can_serve.side_effect = names.__contains__
        mock.generate.return_value = dict(content=key, usage={})
    vaaya = _make_engine("vaaya", cfg)
    multi = MultiEngine(
        [("cloud", groq), ("cloudflare", cf), ("nim", nim), ("vaaya", vaaya)],
        fallbacks=[(e.model, e.engine) for e in ai.fallbacks],
        rate_limit_only={
            e.model: e.rate_limit_of for e in ai.fallbacks if e.rate_limit_of
        },
        verification_model=ai.verification_model,
    )
    return multi, groq, cf, nim, vaaya


def test_rotation_and_no_sticky_private_followup(cfg, router, respx_mock):
    multi, groq, cf, nim, vaaya = router
    primary = cfg.intelligence.default_model
    route = respx_mock.post(URL).respond(200, json=BODY)
    assert multi.generate(MSG, model=primary)["content"] == "cloud"
    groq.generate.side_effect = Limited(60)
    with meter.scope(sink=vaaya._local):
        assert multi.generate(MSG, model=primary)["content"] == "cloudflare"
        cf.generate.side_effect = Limited(100)
        seen = set()
        for _ in CHAT_MODELS:
            with recovery_scope():
                seen.add(multi.generate(MSG, model=primary)["model"])
                assert (
                    multi.verification_model_for(primary)
                    == cfg.intelligence.verification_model
                )
                private = [*MSG, Message(Role.TOOL, "secret", name="connected_search")]
                assert multi.generate(private, model=primary)["content"] == "nim"
        assert seen == set(CHAT_MODELS)
        with meter.background():
            assert multi.generate(MSG, model=primary)["content"] == "nim"
    assert route.call_count == 4


@pytest.mark.parametrize("stream", [True, False])
def test_native_fallback_and_picker(cfg, router, respx_mock, stream):
    multi, groq, cf, nim, vaaya = router
    primary = cfg.intelligence.default_model
    groq.generate.side_effect = EngineConnectionError("offline")
    agent = NativeOpenHandsAgent(multi, primary, tools=[WebSearchTool()])
    route = respx_mock.post(URL).respond(200, json=BODY)
    body = dict(
        model=primary, stream=stream, messages=[dict(role="user", content=QUESTION)]
    )
    with TestClient(create_app(multi, primary, agent=agent, config=cfg)) as client:
        models = client.get("/v1/models").json()["data"]
        assert {m["id"] for m in models if m["owned_by"] == "vaaya"} == set(CHAT_MODELS)
        result = client.post("/v1/chat/completions", json=body)
        assert result.status_code == 200 and "Condensation" in result.text, result.text
        assert route.call_count == 1
        assert snapshot(cfg, vaaya)["shared"]["tpd"]["used"] == 42
        body["messages"].insert(0, dict(role="user", content="private history"))
        result = client.post("/v1/chat/completions", json=body)
        assert result.status_code == 200 and "Condensation" not in result.text
        assert route.call_count == 1


def test_explicit_stream_and_reject_private_context(cfg, router, respx_mock):
    multi, _, _, _, _ = router
    route = respx_mock.post(URL).respond(200, text=STREAM)
    body = dict(
        model=SMALL, stream=True, messages=[dict(role="user", content=QUESTION)]
    )
    with TestClient(create_app(multi, PRIMARY, config=cfg)) as client:
        result = client.post("/v1/chat/completions", json=body)
        assert "rain" in result.text, result.text
        for extra in (
            {"tools": [{"type": "function"}]},
            {"project_id": "secret"},
            {"model": PRIMARY.removesuffix(":free")},
            {"messages": [dict(role="user", content="Find emails about hackathons")]},
            {"messages": [dict(role="system", content="private"), *body["messages"]]},
        ):
            result = client.post("/v1/chat/completions", json={**body, **extra})
            assert result.status_code == 400
    assert route.call_count == 1


@pytest.mark.parametrize(
    "question",
    [
        "Find hackathons from my inbox",
        "How can I reply to this email?",
        "Search Gmail",
        "Explain abc@example.org",
        "What is the password?",
        "Find the tracking number 12345678",
        "Show saved tasks",
        "Search private notes",
        "What is at https://example.org/",
        "Search for the contact in Slack",
    ],
)
def test_private_prompts_denied(question):
    assert not public_question(question)
    assert public_question("Find hackathons for students in India")


@pytest.mark.parametrize("tool", ["web_search", "connected_search"])
def test_public_web_step_and_no_private_tool_dispatch(cfg, router, respx_mock, tool):
    multi, groq, _, _, _ = router
    primary = cfg.intelligence.default_model
    groq.generate.side_effect = EngineConnectionError("offline")
    search = WebSearchTool()
    agent = NativeOpenHandsAgent(multi, primary, tools=[search])
    question = "Find public hackathons for students in India"
    call = {
        "id": "test",
        "type": "function",
        "function": {
            "name": tool,
            "arguments": json.dumps({"query": "India hackathons"}),
        },
    }
    choice = dict(
        message=dict(content=None, tool_calls=[call]), finish_reason="tool_calls"
    )
    route = respx_mock.post(URL).mock(
        side_effect=[
            httpx.Response(200, json=dict(choices=[choice], usage=USAGE)),
            httpx.Response(200, json=BODY),
        ]
    )
    body = dict(model=primary, messages=[dict(role="user", content=question)])
    evidence = ToolResult("web_search", "Public event in Chennai")
    with patch.object(search, "execute", return_value=evidence) as execute:
        with TestClient(create_app(multi, primary, agent=agent, config=cfg)) as client:
            result = client.post("/v1/chat/completions", json=body)
        assert result.status_code == 200, result.text
        if tool == "connected_search":
            assert "only request a public web search" in result.text
            assert route.call_count == 1 and not execute.called
            return
        assert "Condensation" in result.text, result.text
        assert route.call_count == 2 and execute.call_count == 1
        assert groq.generate.call_count == 1
        first, final = [json.loads(c.request.content) for c in route.calls]
        assert first["tools"][0]["function"]["name"] == "web_search"
        assert first["model"] == final["model"]
        assert "tools" not in final and "Chennai" in final["messages"][-1]["content"]


def test_no_private_or_unmarked_dispatch(cfg, respx_mock):
    engine = _make_engine("vaaya", cfg)
    for messages in (
        [Message(Role.USER, QUESTION)],
        [*MSG, Message(Role.TOOL, "private", name="file_read")],
        [*MSG, Message(Role.USER, "Search gmail")],
    ):
        with pytest.raises(ValueError, match="public"):
            engine.generate(messages, model=PRIMARY)
    with meter.background(), pytest.raises(ValueError, match="public"):
        engine.generate(MSG, model=PRIMARY)
    assert not respx_mock.calls


def test_full_pool_skips_network_and_keeps_existing_fallback(cfg, router, respx_mock):
    multi, groq, _, _, vaaya = router
    primary = cfg.intelligence.default_model
    groq.generate.side_effect = EngineConnectionError("offline")
    vaaya._local.quotas.reserve("vaaya", PRIMARY, 200000)
    result = multi.generate(MSG, model=primary)
    assert result["content"] == "nim"
    assert not respx_mock.calls
