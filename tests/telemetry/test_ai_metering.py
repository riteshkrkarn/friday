"""Offline contract tests against real provider adapters and a fake MetricAI sink."""

import asyncio
import json
import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from friday.core import ai_metering as meter
from friday.core.types import Message, Role
from friday.engine.cloud import CloudEngine
from friday.engine.multi import MultiEngine
from friday.engine.nim import NIMEngine
from friday.telemetry.metricai_export import Outbox

MESSAGES = [Message(role=Role.USER, content="sensitive user message")]
NIM = "https://nim.test/v1/chat/completions"
NIM_PUBLIC = "nvidia/nemotron-3.5-super-vl-120b-a12b"
NIM_REPORTED = "private/nvidia/nemotron-3.5-super-120b-a12b"
GROQ = "https://api.groq.com/openai/v1/chat/completions"
USAGE = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}
ANSWER = {
    "model": "openai/gpt-oss-120b",
    "usage": USAGE,
    "choices": [
        {
            "message": {"role": "assistant", "content": "private answer"},
            "finish_reason": "stop",
            "index": 0,
        },
    ],
}


class Events(list):
    def put(self, record):
        self.append(record)

    @property
    def calls(self):
        return [e for e in self if not e.get("event_type")]


@pytest.fixture
def events():
    with meter.scope(sink=(sink := Events())):
        yield sink


@pytest.fixture
def router(monkeypatch):
    import openai

    monkeypatch.setattr(CloudEngine, "_init_clients", lambda self: None)
    cloud = CloudEngine()
    cloud._groq_client = openai.OpenAI(
        api_key="private-key",
        base_url=GROQ.removesuffix("/chat/completions"),
        max_retries=0,
        http_client=httpx.Client(trust_env=False),
    )
    nim = NIMEngine(host="https://nim.test")
    monkeypatch.setattr(nim, "list_models", lambda: ["nim"])
    monkeypatch.setattr(cloud, "list_models", lambda: ["groq/openai/gpt-oss-120b"])
    engine = MultiEngine(
        [("nim", nim), ("cloud", cloud)],
        fallbacks=[
            ("nim", "nim"),
            ("groq/openai/gpt-oss-120b", "cloud"),
        ],
    )
    yield engine
    engine.close()


def test_fallback_is_two_attempts_one_run(router, respx_mock):
    respx_mock.post(NIM).respond(429, json={"detail": "private provider error"})
    respx_mock.post(GROQ).respond(200, json=ANSWER)
    events = Events()
    with meter.scope("planner", sink=events):
        assert router.generate(MESSAGES, model="nim")["content"] == "private answer"
    assert len(events) == 3 and events[-1]["event_type"] == "session_close"
    failed, success = events.calls
    assert failed["provider"] == "nvidia" and not failed["success"]
    assert failed["extra"]["provider_status"] == 429
    assert "input_tokens" not in failed
    assert success["provider"] == "groq" and success["success"]
    assert success["model"] == "openai/gpt-oss-120b"
    assert success["input_tokens"] + success["output_tokens"] == 150
    assert success["agent_id"] == "planner"
    assert len({e["session_id"] for e in events}) == 1
    assert len({e["idempotency_key"] for e in events}) == 3
    for text in ("private", "sensitive", "https://", "Bearer"):
        assert text not in json.dumps(events)


def test_workspace_export_uses_only_the_paired_key(tmp_path, monkeypatch):
    from friday.core.config import load_config

    monkeypatch.setenv("METRICAI_API_KEY", "other-project")
    settings = tmp_path / "config" / "config.toml"
    settings.parent.mkdir()
    settings.write_text('[metricai]\nenv_file = "../.env"\n', encoding="utf-8")
    config = load_config(path=settings)
    workspace = tmp_path / ".env"
    assert meter._export_settings(config) == (False, "")
    workspace.write_text("METRICAI_API_KEY=workspace\n", encoding="utf-8")
    assert meter._export_settings(config) == (False, "")
    workspace.write_text(
        'METRICAI_API_KEY="workspace"\nFRIDAY_METRICAI_ENABLED=true\n',
        encoding="utf-8-sig",
    )
    assert meter._export_settings(config) == (True, "workspace")
    workspace.write_text("FRIDAY_METRICAI_ENABLED=true\n", encoding="utf-8")
    assert meter._export_settings(config) == (True, "")
    config.metricai.enabled = True
    workspace.write_text("FRIDAY_METRICAI_ENABLED=false\n", encoding="utf-8")
    assert meter._export_settings(config) == (False, "")
    config.metricai.env_file = ""
    assert meter._export_settings(config) == (True, "other-project")


def test_local_agent_fallback_and_restart(tmp_path, router, respx_mock, monkeypatch):
    from fastapi.testclient import TestClient

    from friday.agents.native_openhands import NativeOpenHandsAgent
    from friday.core.config import JarvisConfig
    from friday.server.app import create_app

    config = JarvisConfig()
    config.telemetry.db_path = str(tmp_path / "stats.db")
    config.capture.enabled = config.reminders.enabled = config.traces.enabled = False
    config.agent.context_from_memory = False
    monkeypatch.setenv("METRICAI_API_KEY", "never-export")
    nim = respx_mock.post(NIM).respond(429, json={"error": "private error"})
    answer = dict(
        ANSWER, usage=dict(USAGE, prompt_tokens_details={"cached_tokens": 40})
    )
    groq = respx_mock.post(GROQ).respond(200, json=answer)
    agent = NativeOpenHandsAgent(router, "nim")
    app = create_app(router, "nim", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "nim",
                "messages": [{"role": "user", "content": "sensitive user message"}],
            },
        )
        assert "private answer" in response.text
        assert nim.call_count == groq.call_count == 1
        status = client.get("/v1/telemetry/ai").json()
        assert status["local"] and not status["exporting"]
        assert status["agent_runs"] == {"completed": 1}
        success, failure = status["calls"]
        assert success["session_id"] == failure["session_id"]
        assert success["kind"] == "fallback" and failure["kind"] == "initial"
        assert success["input_tokens"] == 120 and success["output_tokens"] == 30
        assert failure["input_tokens"] is None and failure["estimated_input_tokens"] > 0
        counts = {row["provider"]: row for row in status["last_24h"]}
        assert counts["nvidia"]["limited"] == counts["nvidia"]["missing_usage"] == 1
        assert counts["groq"]["fallbacks"] == counts["groq"]["last_minute"] == 1
        assert counts["groq"]["cached_tokens"] == 40
        for text in ("sensitive", "private", "never-export", "Bearer", "https://"):
            assert text not in json.dumps(status)
            assert text.encode() not in (tmp_path / "stats.ai.db").read_bytes()
    with TestClient(app) as client:
        assert client.get("/v1/telemetry/ai").json()["calls"] == status["calls"]
        assert client.post("/v1/telemetry/reset").json()["records_cleared"] >= 2
        assert not client.get("/v1/telemetry/ai").json()["calls"]


@pytest.mark.asyncio
async def test_local_stream_and_worker(tmp_path, monkeypatch, respx_mock):
    from friday.core.config import JarvisConfig
    from friday.server.cloud_router import stream_cloud

    config = JarvisConfig()
    config.telemetry.db_path = str(tmp_path / "local.db")
    config.metricai.enabled = True
    monkeypatch.delenv("METRICAI_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    frames = [
        {"choices": [{"delta": {"content": "exact answer"}}]},
        {"choices": [], "usage": USAGE, "x_groq": {"usage": {"queue_time": 0.002}}},
    ]
    route = respx_mock.post(GROQ).respond(
        200,
        text="".join("data: " + json.dumps(x) + "\n\n" for x in frames)
        + "data: [DONE]\n\n",
    )
    monitor = meter.acquire(config)
    try:
        tokens = [
            s async for s in stream_cloud("groq/openai/gpt-oss-120b", MESSAGES, 0, 512)
        ]
        assert tokens == ["exact answer"] and route.call_count == 1

        def worker():
            with meter.scope("worker"), meter.attempt_kind("retry"):
                meter.invoke("groq", lambda **kw: {}, model="gsk_secret")

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        status = monitor.status()
        assert not status["exporting"] and status["error"] == "unavailable"
        unknown, stream = status["calls"]
        assert unknown["kind"] == "retry" and unknown["model"] == "unknown"
        assert (
            unknown["input_tokens"] is None and "estimated_input_tokens" not in unknown
        )
        assert stream["stream"] and stream["input_tokens"] == 120
        assert stream["first_token_latency_ms"] >= 0
        assert stream["timing"]["queue_ms"] == 2
        assert stream["timing"]["request_ms"] >= 0
        assert "exact answer" not in json.dumps(status)
    finally:
        meter.release(monitor)


def test_local_opt_out_and_storage_error(tmp_path):
    from friday.core.config import JarvisConfig

    config = JarvisConfig()
    config.telemetry.ai_usage = False
    assert meter.acquire(config) is None
    config.telemetry.ai_usage = True
    config.telemetry.enabled = False
    assert meter.acquire(config) is None
    config.telemetry.enabled = True
    blocked = tmp_path / "file"
    blocked.touch()
    config.telemetry.db_path = str(blocked / "telemetry.db")
    monitor = meter.acquire(config)
    try:
        with meter.scope(sink=monitor):
            assert meter.invoke("groq", lambda: ANSWER) is ANSWER
            with pytest.raises(ValueError, match="original error"):
                meter.invoke(
                    "groq", lambda: (_ for _ in ()).throw(ValueError("original error"))
                )
        assert monitor.status()["local_dropped"] == 2
    finally:
        meter.release(monitor)


def test_sdk_retries_are_real_attempts(events):
    import openai

    count = 0

    def reply(request):
        nonlocal count
        count += 1
        if count == 1:
            raise httpx.ConnectError("private", request=request)
        if count == 2:
            return httpx.Response(503, json={"error": "private"})
        return httpx.Response(200, json=ANSWER)

    with openai.OpenAI(
        api_key="fake",
        max_retries=2,
        http_client=httpx.Client(transport=httpx.MockTransport(reply)),
    ) as client:
        for _ in range(2):
            meter.invoke(
                "openai", client.chat.completions.create, model="gpt", messages=[]
            )
    assert count == 4
    assert [e["success"] for e in events.calls] == [False, False, True, True]
    assert len({e["idempotency_key"] for e in events.calls}) == count


@pytest.mark.parametrize("rpm,expected", [(10, 3), (1, 1)])
def test_agent_sdk_retries_then_one_fallback(
    router, events, respx_mock, monkeypatch, tmp_path, rpm, expected
):
    from friday.agents.hybrid import _openai_retry
    from friday.agents.native_openhands import NativeOpenHandsAgent
    from friday.engine.quotas import Quotas
    from friday.tools.calculator import CalculatorTool

    _openai_retry.patch_openai_globally()
    monkeypatch.setattr(time, "sleep", lambda delay: None)
    router._fallbacks.reverse()
    primary = router._fallbacks[0][0]
    cloud = router._engine_for(primary)
    cloud._groq_client = cloud._groq_client.with_options(max_retries=2)
    events.quotas = Quotas(tmp_path / "quota.db", {"groq": {"rpm": rpm}})
    failed = respx_mock.post(GROQ).mock(side_effect=httpx.ReadTimeout("slow"))
    tool = {
        "id": "calc-1",
        "type": "function",
        "function": {
            "name": "calculator",
            "arguments": '{"expression":"137*24+19*18"}',
        },
    }
    selection = {
        "model": "nim",
        "choices": [{"message": {"content": "", "tool_calls": [tool]}}],
        "usage": USAGE,
    }
    fallback = respx_mock.post(NIM).mock(
        side_effect=[
            httpx.Response(200, json=selection),
            httpx.Response(200, json={**ANSWER, "model": "nim"}),
        ]
    )
    agent = NativeOpenHandsAgent(router, primary, tools=[CalculatorTool()])
    result = agent.run("Use the calculator to total 137*24+19*18.")
    assert [
        (t.tool_name, t.success, float(t.content)) for t in result.tool_results
    ] == [("calculator", True, 3630)]
    assert failed.call_count == expected
    assert fallback.call_count == 2
    assert [e["extra"]["attempt_kind"] for e in events.calls] == [
        "initial",
        *(["retry"] * (expected - 1)),
        "fallback",
        "initial",
    ]
    assert len({e["idempotency_key"] for e in events.calls}) == expected + 2
    assert len({e["session_id"] for e in events.calls}) == 1


def test_nim_price_id_and_original_reach_metricai(tmp_path, monkeypatch, respx_mock):
    pytest.importorskip("metricai")
    from friday.telemetry.ai_usage import UsageMonitor

    monkeypatch.setenv("METRICAI_PROXY_URL", "https://metricai.test")
    provider = respx_mock.post(NIM).respond(200, json={**ANSWER, "model": NIM_REPORTED})
    ingest = respx_mock.post("https://metricai.test/v1/sdk/events").respond(202)
    box = Outbox(str(tmp_path / "queue.db"), "fake")
    monitor = UsageMonitor(tmp_path / "local.db", box)
    engine = NIMEngine(host="https://nim.test")
    try:
        with meter.scope(sink=monitor):
            result = engine.generate(MESSAGES, model=NIM_PUBLIC)
        assert result["model"] == NIM_REPORTED
        assert provider.call_count == 1
        assert json.loads(provider.calls[0].request.content)["model"] == NIM_PUBLIC
        assert box.send_one() and box.send_one() and not box.send_one()
        attempt, close = [json.loads(c.request.content) for c in ingest.calls]
        assert attempt["provider"] == "nvidia" and attempt["model"] == NIM_PUBLIC
        assert attempt["metadata"]["original_model_id"] == NIM_REPORTED
        assert attempt["input_tokens"] == 120 and attempt["output_tokens"] == 30
        assert close["event_type"] == "session_close"
        assert close["session_id"] == attempt["session_id"]
        local = monitor.status()["calls"][0]
        assert local["model"] == NIM_PUBLIC
        assert local["extra"]["original_model_id"] == NIM_REPORTED
    finally:
        engine.close()
        monitor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["stream", "stream_full"])
async def test_nim_stream_preserves_deployment_across_frames(
    method, events, respx_mock
):
    frames = [
        {"model": NIM_REPORTED, "choices": [{"delta": {"content": "ok"}}]},
        {"model": NIM_PUBLIC, "choices": []},
        {"choices": [], "usage": USAGE},
    ]
    body = "".join(f"data: {json.dumps(f)}\n\n" for f in frames) + "data: [DONE]\n\n"
    respx_mock.post(NIM).respond(200, text=body)
    engine = NIMEngine(host="https://nim.test")
    try:
        async for _ in getattr(engine, method)(MESSAGES, model=NIM_PUBLIC):
            pass
    finally:
        engine.close()
    (attempt,) = events.calls
    assert attempt["model"] == NIM_PUBLIC
    assert attempt["extra"]["metadata"]["original_model_id"] == NIM_REPORTED
    assert attempt["input_tokens"] == 120 and attempt["output_tokens"] == 30


def test_nim_normalization_is_provider_scoped_and_filters_unsafe_ids(events):
    with meter.Attempt("nvidia", NIM_PUBLIC) as call:
        call.observe({"model": "private/nvidia/nvapi-secret"})
    with meter.Attempt("groq", "requested") as call:
        call.observe({"model": "resolved"})
    with meter.Attempt("nvidia", NIM_REPORTED):
        pass
    safe, other, deployment = events.calls
    assert safe["model"] == NIM_PUBLIC and "metadata" not in safe["extra"]
    assert "nvapi-secret" not in json.dumps(events)
    assert other["model"] == "resolved" and "metadata" not in other["extra"]
    assert deployment["model"] == NIM_REPORTED.removeprefix("private/")
    assert deployment["extra"]["metadata"]["original_model_id"] == NIM_REPORTED


def test_nim_preserves_real_counts_before_estimation(events, respx_mock):
    respx_mock.post(NIM).respond(200, json={**ANSWER, "usage": {"prompt_tokens": 1}})
    engine = NIMEngine(host="https://nim.test")
    try:
        engine.generate(MESSAGES, model="nim")
        assert events.calls[0]["input_tokens"] == 1
        assert "output_tokens" not in events.calls[0]
    finally:
        engine.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["stream", "stream_full"])
@pytest.mark.parametrize("fallback", [False, True])
async def test_usage_only_last_frame(
    router, method, fallback, respx_mock, events, monkeypatch
):
    monkeypatch.setenv("GROQ_API_KEY", "private-key")
    body = "\n\n".join(
        [
            'data: {"choices":[{"index":0,"delta":{"content":"private"}}]}',
            'data: {"choices":[],"usage":{"prompt_tokens":120,"completion_tokens":30}}',
            "data: [DONE]",
            "",
        ]
    )
    if fallback:
        respx_mock.post(NIM).respond(429)
    route = respx_mock.post(GROQ if fallback else NIM).respond(200, text=body)
    chunks = [c async for c in getattr(router, method)(MESSAGES, model="nim")]
    assert len(chunks) == 1
    assert len(events.calls) == 1 + int(fallback)
    assert json.loads(route.calls[0].request.content)["stream_options"]["include_usage"]
    record = events.calls[-1]
    assert record["input_tokens"] == 120 and record["output_tokens"] == 30
    assert record["first_token_latency_ms"] >= 0
    assert record["success"] and not record["stream_interrupted"]
    assert "private" not in json.dumps(events)


@pytest.mark.asyncio
async def test_partial_stream_closes_once(events, respx_mock):
    respx_mock.post(NIM).respond(
        200, text='data: {"choices":[{"delta":{"content":"a"}}]}\n'
    )
    engine = NIMEngine(host="https://nim.test")
    it = engine.stream(MESSAGES, model="nim")
    assert await anext(it) == "a"
    await it.aclose()
    await it.aclose()
    engine.close()
    assert len(events.calls) == 1
    assert events.calls[0]["stream_interrupted"]
    assert "output_tokens" not in events.calls[0]


@pytest.mark.asyncio
async def test_concurrent_sessions_and_late_worker():
    events = Events()
    barrier = threading.Barrier(2)
    release = threading.Event()

    def perform():
        with meter.Attempt("groq", "gpt"):
            barrier.wait(timeout=5)
            release.wait(timeout=5)

    async def run(role):
        with meter.scope(role, sink=events):
            task = asyncio.create_task(asyncio.to_thread(perform))
            await asyncio.sleep(0.05)
        return task

    workers = await asyncio.gather(run("planning"), run("research"))
    release.set()
    await asyncio.gather(*workers)
    assert {e["agent_id"] for e in events.calls} == {"planning", "research"}
    assert len({e["session_id"] for e in events.calls}) == 2
    for call in events.calls:
        assert [
            e.get("event_type") for e in events if e["session_id"] == call["session_id"]
        ] == [None, "session_close"]


def test_outbox_ack_replay_and_privacy(tmp_path, monkeypatch, respx_mock):
    pytest.importorskip("metricai")
    monkeypatch.setenv("OPENAI_API_KEY", "must-never-leave")
    monkeypatch.setenv("METRICAI_PROXY_URL", "https://metricai.test")
    path = str(tmp_path / "usage.db")
    route = respx_mock.post("https://metricai.test/v1/sdk/events").mock(
        side_effect=[httpx.Response(503), httpx.Response(200), httpx.Response(200)]
    )
    box = Outbox(path, "fake")
    with meter.scope("research", sink=box):
        with meter.Attempt("nvidia", "sample") as call:
            call.observe(ANSWER)
    assert box.status()["queued"] == 2
    assert not box.send_one()
    assert len(route.calls) == 1
    assert box._client.config.active_providers == ()
    assert box.status()["retrying"] == 1
    box.close()
    other = Outbox(path, "new-project")
    assert not other.send_one()
    other.close()
    box = Outbox(path, "fake")
    monkeypatch.setattr(time, "time", lambda: 2500000000)
    assert box.send_one() and box.send_one() and not box.send_one()
    assert box.status()["queued"] == 0
    first, replay, close = [r.request for r in route.calls]
    assert first.headers["Idempotency-Key"] == replay.headers["Idempotency-Key"]
    assert json.loads(first.content) == json.loads(replay.content)
    assert b"private" not in first.content and "must-never-leave" not in str(
        first.headers
    )
    assert json.loads(close.content)["event_type"] == "session_close"
    box.close()


def test_queue_bound_and_disabled_path(tmp_path):
    events = Events()
    with meter.scope(sink=events):
        with meter.scope("no-ai-here"):
            pass
    assert not events
    box = Outbox(str(tmp_path / "test.db"), "fake", capacity=2)
    with meter.scope(sink=box):
        for _ in range(2):
            with meter.Attempt("ollama", "local"):
                pass
    assert box.status()["queued"] == 2
    assert box.status()["dropped"] == 1
    box.close()
    assert (
        meter.acquire(SimpleNamespace(metricai=SimpleNamespace(enabled=False))) is None
    )


@pytest.mark.parametrize("stream", [False, True])
def test_app_sends_ai_only(tmp_path, monkeypatch, stream):
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from friday.agents.native_openhands import NativeOpenHandsAgent
    from friday.core.config import JarvisConfig
    from friday.server.app import create_app
    from friday.tools.item_tools import ItemStoreTool

    monkeypatch.setenv("METRICAI_API_KEY", "synthetic-only")
    monkeypatch.setattr(Outbox, "start", lambda self: None)
    config = JarvisConfig()
    config.metricai.enabled = True
    config.metricai.db_path = str(tmp_path / "events.db")
    config.telemetry.db_path = str(tmp_path / "telemetry.db")
    config.metricai.pricing = {"groq:gpt": "unpriced"}
    config.agent.context_from_memory = False
    config.capture.enabled = config.reminders.enabled = False
    engine = MagicMock(engine_id="mock")
    agent = NativeOpenHandsAgent(
        engine, "mock", tools=[ItemStoreTool(str(tmp_path / "items.db"))]
    )
    app = create_app(engine, "mock", agent=agent, config=config)

    @app.post("/test-ai")
    def ai_only():
        with meter.scope("research"):
            with meter.Attempt("groq", "gpt") as attempt:
                attempt.observe(ANSWER | {"model": "gpt"})

    with TestClient(app) as client:
        client.get("/health")
        client.get("/route-that-does-not-exist")
        client.post("/v1/chat/completions", json={})
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "mock",
                "stream": stream,
                "messages": [
                    {"role": "user", "content": "List my tasks with status open"}
                ],
            },
        )
        assert response.status_code == 200
        assert client.get("/v1/telemetry/ai").json()["queued"] == 0
        assert client.post("/test-ai").status_code == 200
        status = client.get("/v1/telemetry/ai").json()
        assert status["queued"] == 2
        assert len(status["calls"]) == 1
        assert status["calls"][0]["pricing"] == "unpriced"
        assert "synthetic-only" not in json.dumps(status)
    assert meter.current() is None


def test_tool_worker_and_ai_services(events, monkeypatch, respx_mock):
    import sys
    from unittest.mock import MagicMock

    from friday.core.types import ToolCall
    from friday.memory.search import CloudVectors
    from friday.speech.deepgram import DeepgramSpeechBackend
    from friday.tools._stubs import ToolExecutor
    from friday.tools.web_search import WebSearchTool

    monkeypatch.setenv("OPENAI_API_KEY", "private")
    respx_mock.post("https://api.openai.com/v1/embeddings").respond(
        200,
        json={
            "data": [{"index": 0, "embedding": [0.1]}],
            "usage": {"prompt_tokens": 9},
        },
    )
    respx_mock.post("https://api.deepgram.com/v1/listen").respond(
        200, json={"metadata": {"duration": 4.5}, "results": {"channels": []}}
    )
    fake = MagicMock()
    fake.TavilyClient.return_value.search.return_value = {
        "results": [],
        "usage": {"credits": 2},
    }
    monkeypatch.setitem(sys.modules, "tavily", fake)
    with meter.scope("research"):
        CloudVectors().embed(["private"])
        DeepgramSpeechBackend(api_key="private").transcribe(b"private")
        tool = WebSearchTool(api_key="private", engine="tavily")
        executor = ToolExecutor([tool])
        executor.execute(ToolCall("search", "web_search", '{"query":"private topic"}'))
    assert [e["provider"] for e in events.calls] == ["openai", "deepgram", "tavily"]
    embedding, voice, search = events.calls
    assert embedding["input_tokens"] == 9
    assert voice["modalities"]["audio_seconds"] == 4.5
    assert search["extra"]["tool_name"] == "web_search"
    assert search["extra"]["credits"] == 2 and search["agent_id"] == "research"
    assert len({e["session_id"] for e in events.calls}) == 1
    assert "private" not in json.dumps(events)


def test_temperature_retry_counts_once_per_send(events):
    from unittest.mock import MagicMock

    from friday.engine.cloud import _chat_completion_with_temperature_retry

    client = MagicMock()
    client.chat.completions.create.side_effect = [
        ValueError("temperature unsupported_value"),
        ANSWER,
    ]
    _chat_completion_with_temperature_retry(
        client, {"model": "gpt", "temperature": 0.7}
    )
    assert [e["success"] for e in events.calls] == [False, True]


def test_dispatch_worker_retries_same_key_after_missing_ack(tmp_path):
    class Delivery:
        def __init__(self):
            self.keys = []
            self.done = threading.Event()

        def track(self, **record):
            self.keys.append(record["idempotency_key"])
            if len(self.keys) == 1:
                return None
            if record.get("event_type") == "session_close":
                self.done.set()
            return {"ok": True, "status_code": 200}

        def shutdown(self):
            pass

    client = Delivery()
    box = Outbox(str(tmp_path / "worker.db"), "test", client=client)
    box.start()
    try:
        with meter.scope(sink=box):
            with meter.Attempt("nvidia", "gpt"):
                pass
        assert client.done.wait(5)
    finally:
        box.close()
    assert len(client.keys) == 3 and client.keys[0] == client.keys[1] != client.keys[2]


def test_anthropic_stream_retries_on_open(events):
    anthropic = pytest.importorskip("anthropic")
    frames = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude",
                "content": [],
                "usage": {"input_tokens": 20, "output_tokens": 1},
            },
        },
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn"},
            "usage": {"output_tokens": 9},
        },
        {"type": "message_stop"},
    ]
    body = "".join(
        f"event: {item['type']}\ndata: {json.dumps(item)}\n\n" for item in frames
    )
    http = getattr(anthropic._base_client, "httpx2", httpx)
    responses = iter(
        [
            http.Response(429, headers={"retry-after-ms": "1"}),
            http.Response(
                200, headers={"content-type": "text/event-stream"}, text=body
            ),
        ]
    )
    transport = http.MockTransport(lambda _: next(responses))
    with anthropic.Anthropic(
        api_key="private", max_retries=1, http_client=http.Client(transport=transport)
    ) as client:
        with meter.message_stream(
            client.messages, model="claude", messages=[], max_tokens=100
        ) as (stream, attempt):
            for frame in stream:
                attempt.observe(frame)
            attempt.observe(stream.get_final_message())
    failure, success = events.calls
    assert failure["extra"]["provider_status"] == 429
    assert failure["stream_interrupted"] and success["success"]
    assert success["input_tokens"] == 20 and success["output_tokens"] == 9


def test_external_agent_only_counts_provider_reports(events, monkeypatch):
    from unittest.mock import MagicMock

    from friday.agents import opencode

    agent = opencode.OpenCodeAgent(
        MagicMock(),
        "local",
        api_version="v2",
        provider_base_url="http://localhost:1234/v1",
    )
    monkeypatch.setattr(agent, "_ensure_server", lambda: None)
    monkeypatch.setattr(agent, "_execution_denied_result", lambda: None)
    client = MagicMock()
    client.__enter__.return_value.post.return_value.json.return_value = {"id": "test"}
    monkeypatch.setattr(agent, "_client", lambda: client)
    record = {
        "type": "assistant",
        "id": "a",
        "content": [],
        "finish": "stop",
        "tokens": {"input": 5, "output": 6},
    }
    monkeypatch.setattr(
        opencode,
        "_fetch_v2_messages",
        lambda *_: [
            record,
            record,
            dict(record, id="b"),
            {"type": "idle", "outcome": "succeeded"},
        ],
    )
    result = agent.run("private")
    assert not result.metadata.get("error")
    assert len(events.calls) == 2
    for call in events.calls:
        assert call["input_tokens"] == 5 and call["output_tokens"] == 6
        assert "latency_ms" not in call
        assert call["extra"]["source"] == "provider_report"


def test_modalities_and_streaming_snapshots(events):
    meter.invoke("openai", lambda: {"data": [{"url": "private"}]}, _images=True)
    assert events.calls[0]["modalities"] == {"image_count": 1}
    snapshots = [
        {"usage_metadata": {"prompt_token_count": 8, "candidates_token_count": n}}
        for n in (1, 2, 3)
    ]
    assert (
        list(meter.invoke("gemini", lambda: iter(snapshots), _stream=True)) == snapshots
    )
    assert len(events.calls) == 2
    assert (
        events.calls[1]["input_tokens"] == 8 and events.calls[1]["output_tokens"] == 3
    )
    assert "private" not in json.dumps(events)


def test_hybrid_adapter_skips_already_metered_calls(events):
    class Client:
        def original(self, **kwargs):
            return ANSWER

        def create(self, **kwargs):
            return meter.hybrid_create("openai", Client.original, self, **kwargs)

    client = Client()
    client.create(model="outside-hybrid")
    assert not events.calls
    with meter.hybrid_run():
        client.create(model="via-third-party")
        meter.invoke("groq", client.create, model="via-friday")
    assert [call["provider"] for call in events.calls] == ["openai", "groq"]
    assert sum(e["input_tokens"] for e in events.calls) == 240


def test_lost_ack_after_fallback_cannot_rebill_or_repeat_inference(
    tmp_path, router, respx_mock, monkeypatch
):
    nim = respx_mock.post(NIM).respond(429)
    groq = respx_mock.post(GROQ).respond(200, json=ANSWER)
    accepted = {}
    deliveries = []

    class Ingest:
        def track(self, **event):
            key = event["idempotency_key"]
            deliveries.append(key)
            accepted.setdefault(key, event)
            if len(deliveries) == 2:
                # The receiver persisted the successful call, then the ACK was lost.
                raise TimeoutError()
            return {"ok": True, "status_code": 200}

        def shutdown(self):
            pass

    path = str(tmp_path / "outbox.db")
    box = Outbox(path, "test", client=Ingest())
    with meter.scope(sink=box):
        router.generate(MESSAGES, model="nim")
    assert box.send_one() and not box.send_one()
    box.close()
    monkeypatch.setattr(time, "time", lambda: 2500000000)
    box = Outbox(path, "test", client=Ingest())
    assert box.send_one() and box.send_one()
    assert box.status()["queued"] == 0
    box.close()
    assert nim.call_count == groq.call_count == 1
    assert len(deliveries) == 4 and deliveries[1] == deliveries[2]
    attempts = [e for e in accepted.values() if e.get("event_type") != "session_close"]
    assert len(attempts) == 2
    assert (
        sum(e.get("input_tokens", 0) + e.get("output_tokens", 0) for e in attempts)
        == 150
    )
    assert len({e["user_id"] for e in accepted.values()}) == 1
    assert len({e["session_id"] for e in accepted.values()}) == 1
