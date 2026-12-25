"""Offline timing contracts, including actual Chat routes and worker boundaries."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from friday.core import ai_metering as meter
from friday.core import chat_latency as latency
from friday.telemetry.ai_usage import UsageMonitor
from tests.release import long_chat, runner
from tests.release.test_history_cases import GROQ_REPLY
from tests.telemetry.test_ai_metering import ANSWER, GROQ, NIM, router  # noqa: F401


def check_total(row):
    stages = ("preprocessing", "provider", "tool", "validation", "other")
    parts = [row[f"{s}_ms"] for s in stages]
    assert min(parts) >= 0
    assert sum(parts) == pytest.approx(row["total_ms"], abs=0.003)


@pytest.fixture
def sink(tmp_path):
    monitor = UsageMonitor(tmp_path / "usage.db")
    yield monitor
    monitor.close()


async def run_request(sink, app):
    async def discard(_message):
        pass

    scope = {"type": "http", "path": "/v1/chat/completions", "method": "POST"}
    await meter.RunContext(app, SimpleNamespace(ai_meter=sink))(scope, None, discard)


async def finish(send):
    await send({"type": "http.response.start", "status": 200})
    await send({"type": "http.response.body", "body": b"ok"})


@pytest.mark.asyncio
async def test_nested_provider_and_failed_retry_are_counted_once(sink, monkeypatch):
    now = 0
    monkeypatch.setattr(latency, "perf_counter_ns", lambda: now * 1_000_000)

    def failed():
        nonlocal now
        now += 10
        raise TimeoutError

    def success(**kwargs):
        nonlocal now
        now += 7
        return {}

    async def app(scope, receive, send):
        nonlocal now
        now += 3
        with pytest.raises(TimeoutError):
            meter.post("test", "mock", failed)
        now += 4  # Wait before retry
        with latency.measure("tool"):
            now += 2
            with meter.attempt_kind("retry"):
                await asyncio.to_thread(meter.invoke, "test", success, model="mock")
            now += 6
        with latency.measure("validation"):
            now += 1
        now += 5
        await finish(send)
        now += 100  # Post-response background work

    await run_request(sink, app)
    status = sink.status()
    [row] = status["chat_latency"]
    assert {call["session_id"] for call in status["calls"]} == {row["session_id"]}
    assert [call["kind"] for call in status["calls"]] == ["retry", "initial"]
    assert row["preprocessing_ms"] == 3
    assert row["provider_ms"] == 17 and row["provider_count"] == 2
    assert row["tool_ms"] == 8 and row["tool_count"] == 1
    assert row["validation_ms"] == 1 and row["validation_count"] == 1
    assert row["other_ms"] == 9 and row["total_ms"] == 38
    check_total(row)


@pytest.mark.asyncio
async def test_cancelled_request_clips_late_work_and_isolates_context(sink):
    ready = asyncio.Event()
    release = asyncio.Event()

    async def worker():
        with latency.measure("tool"):
            ready.set()
            await release.wait()

    async def interrupted(scope, receive, send):
        nonlocal task
        task = asyncio.create_task(worker())
        await ready.wait()
        raise asyncio.CancelledError

    async def other(scope, receive, send):
        await ready.wait()
        with latency.measure("validation"):
            await asyncio.sleep(0)
        await finish(send)

    task = None
    results = await asyncio.gather(
        run_request(sink, interrupted), run_request(sink, other), return_exceptions=True
    )
    assert isinstance(results[0], asyncio.CancelledError) and results[1] is None
    rows = sink.status()["chat_latency"]
    release.set()
    await task
    assert rows == sink.status()["chat_latency"]
    assert len({row["session_id"] for row in rows}) == 2
    for row in rows:
        check_total(row)
        assert row["tool_count"] == int(row["interrupted"])
        assert row["validation_count"] == int(not row["interrupted"])


@pytest.mark.asyncio
async def test_no_export_or_attempt_for_local_turn(sink):
    exporter = MagicMock()
    exporter.status.return_value = {}
    sink.exporter = exporter

    async def app(scope, receive, send):
        await finish(send)

    await run_request(sink, app)
    exporter.put.assert_not_called()
    assert sink.status()["calls"] == []
    assert len(sink.status()["chat_latency"]) == 1
    assert sink.clear_local() == 1
    assert not sink.status()["chat_latency"]
    disabled = UsageMonitor(None, exporter)
    await run_request(disabled, app)
    assert "chat_latency" not in disabled.status()
    exporter.put.assert_not_called()


@pytest.mark.asyncio
async def test_stream_error_before_last_frame_is_saved(sink):
    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/event-stream; charset=utf-8")],
            }
        )
        with meter.Attempt("test", "mock", stream=True):
            await send({"type": "http.response.body", "more_body": True})
            raise OSError("private upstream error")

    with pytest.raises(OSError):
        await run_request(sink, app)
    [row] = sink.status()["chat_latency"]
    assert row["interrupted"] and row["stream"]
    assert row["provider_count"] == 1
    check_total(row)
    assert "private" not in json.dumps(row)


@pytest.mark.asyncio
async def test_quota_denial_is_not_a_provider_call(sink):
    sink.quotas = MagicMock()
    sink.quotas.reserve.side_effect = ValueError("denied")

    async def app(scope, receive, send):
        with pytest.raises(ValueError, match="denied"):
            meter.post("test", "mock", pytest.fail, json={"messages": []})
        await finish(send)

    await run_request(sink, app)
    [row] = sink.status()["chat_latency"]
    assert row["provider_count"] == row["provider_ms"] == 0
    assert not sink.status()["calls"]


def test_chat_retention_and_limit(sink):
    with sink._database() as db:
        db.execute("INSERT INTO chat_latency VALUES('expired',0,'{}')")
    for n in range(21):
        sink.record_chat_latency(str(n), {"total_ms": n})
    rows = sink.status()["chat_latency"]
    assert len(rows) == 20 and rows[0]["total_ms"] == 20
    assert sink.clear_local() == 21


def test_nim_to_groq_fallback(tmp_path, monkeypatch, respx_mock, router):  # noqa: F811
    runner.isolated_profile(tmp_path, monkeypatch)
    config = runner.JarvisConfig()
    config.capture.enabled = config.reminders.enabled = config.traces.enabled = False
    config.agent.context_from_memory = False
    config.telemetry.db_path = str(tmp_path / "fallback.db")
    nim = respx_mock.post(NIM).respond(429, json={"error": "limited"})
    usage = dict(
        ANSWER["usage"],
        queue_time=0,
        prompt_time=0.0123456,
        completion_time=0.123,
        total_time=0.1353456,
    )
    groq = respx_mock.post(GROQ).respond(200, json=dict(ANSWER, usage=usage))
    agent = runner.NativeOpenHandsAgent(router, "nim")
    app = runner.create_app(router, "nim", agent=agent, config=config)
    with runner.TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "nim",
                "messages": [{"role": "user", "content": "Explain gravity"}],
            },
        )
        assert "private answer" in response.text
        assert nim.call_count == groq.call_count == 1
        status = client.get("/v1/telemetry/ai").json()
        [row] = status["chat_latency"]
        assert row["provider_count"] == 2 and row["provider_ms"] > 0
        assert {c["session_id"] for c in status["calls"]} == {row["session_id"]}
        check_total(row)
        [saved] = runner.recorded_timings(app.state.ai_meter)
        failed, success = saved["attempts"]
        assert failed["status"] == 429 and failed["kind"] == "initial"
        assert "queue_ms" not in failed and "prompt_ms" not in failed
        assert success["kind"] == "fallback" and success["status"] == 200
        assert success["queue_ms"] == 0 and success["prompt_ms"] == 12.346
        assert (
            success["generation_ms"] == 123 and success["provider_total_ms"] == 135.346
        )
        assert success["request_ms"] > 0 and failed["request_ms"] > 0
        assert "private" not in json.dumps(saved) and "session_id" not in saved


def test_request_clock_and_local_only_snapshot(sink, monkeypatch):
    exporter = sink.exporter = MagicMock()
    exporter.status.return_value = {}
    clock = 0
    monkeypatch.setattr(meter.time, "perf_counter_ns", lambda: clock)
    with meter.scope(sink=sink):
        attempt = meter.Attempt("groq", "model", stream=True)
        clock += 30_000_000  # Before admission
        with attempt:
            clock += 1_000_000
            attempt.observe({"usage": {"queue_time": 0.04, "prompt_time": 0.003}})
            attempt.start_timing()  # Later stream chunks do not restart the clock.
            clock += 2_125_000
            attempt.observe(
                {
                    "usage": {"completion_tokens": 5},
                    "x_groq": {"usage": {"queue_time": 0, "completion_time": 0.002}},
                }
            )
        meter.reported_call("groq", "model", {"input_tokens": 1, "queue_time": 1})
    report, call = sink.status()["calls"]
    assert "timing" not in report
    assert call["timing"] == {
        "request_ms": 3.125,
        "queue_ms": 0,
        "prompt_ms": 3,
        "generation_ms": 2,
    }
    assert call["output_tokens"] == 5
    assert "timing" not in str(exporter.put.call_args_list)


def test_partial_invalid_values_and_ollama_units(sink):
    with meter.scope(sink=sink):
        with meter.Attempt("nvidia", "nim") as attempt:
            attempt.observe(
                {
                    "usage": {
                        "queue_time": -1,
                        "prompt_time": True,
                        "total_time": float("nan"),
                        "completion_time": float("inf"),
                        "prompt_tokens": 11,
                    }
                }
            )
            attempt.observe({"usage": {"prompt_time": "private", "completion_time": 0}})
        with meter.Attempt("ollama", "local") as attempt:
            attempt.observe(
                {
                    "prompt_eval_duration": 2_125_000,
                    "eval_duration": 20_000_000,
                    "total_duration": 24_000_000,
                    "load_duration": 1_875_000,
                }
            )
    local, nim = sink.status()["calls"]
    assert nim["input_tokens"] == 11 and nim["timing"]["generation_ms"] == 0
    assert set(nim["timing"]) == {"request_ms", "generation_ms"}
    assert local["timing"]["prompt_ms"] == 2.125
    assert local["timing"]["generation_ms"] == 20
    assert local["timing"]["provider_total_ms"] == 24
    assert "queue_ms" not in local["timing"]


@pytest.mark.parametrize("stream", [False, True])
def test_recorded_validator_and_prompt(tmp_path, monkeypatch, stream):
    runner.isolated_profile(tmp_path, monkeypatch)
    stats = long_chat.run(tmp_path, "offline", stream, "station", replay=GROQ_REPLY)
    assert stats["calls"] == 1 and stats["requests"] == 0
    assert stats["sent_messages"] == 34
    assert all(stats["quality"].values())
    row = stats["latency"]
    check_total(row)
    assert row["stream"] is stream and not row["interrupted"]
    assert row["provider_count"] == row["tool_count"] == 0
    assert row["validation_count"] == 2 and row["validation_ms"] > 0


@pytest.mark.parametrize("stream", [False, True])
def test_metered_mock_and_local_tool(tmp_path, monkeypatch, stream):
    runner.isolated_profile(tmp_path, monkeypatch)
    config = runner.JarvisConfig()
    config.capture.enabled = config.reminders.enabled = config.traces.enabled = False
    config.agent.context_from_memory = False
    config.telemetry.db_path = str(tmp_path / "test.db")
    with runner.provider_session("offline", 0) as (engine, network):

        def generate(prompt, **kwargs):
            return meter.invoke(
                "groq", lambda **kw: {"content": "Synthetic reply"}, model="mock"
            )

        engine.generate = generate
        agent = runner.NativeOpenHandsAgent(
            engine, "mock", tools=[runner.CalculatorTool()]
        )
        app = runner.create_app(engine, "mock", agent=agent, config=config)
        with runner.TestClient(app) as client:
            for question in ("What is 15 + 9?", "Explain synthetic examples."):
                response = client.post(
                    "/v1/chat/completions",
                    json={
                        "model": "mock",
                        "stream": stream,
                        "use_personal_memory": False,
                        "messages": [{"role": "user", "content": question}],
                    },
                )
                text = runner.decode(response, stream).text
                assert ("24" if "15" in question else "Synthetic reply") in text
            status = client.get("/v1/telemetry/ai").json()
            model, tool = status["chat_latency"]
            assert model["session_id"] == status["calls"][0]["session_id"]
            assert model["provider_count"] == 1 and model["provider_ms"] > 0
            assert tool["tool_count"] == 1 and tool["tool_ms"] > 0
            assert model["tool_ms"] == tool["provider_ms"] == 0
            for row in (model, tool):
                assert row["stream"] is stream and row["http_status"] == 200
                assert row["validation_count"] == 1
                check_total(row)
            assert network.sent == 0
            assert "Synthetic" not in json.dumps(status["chat_latency"])
    restarted = UsageMonitor(tmp_path / "test.db")
    try:
        assert restarted.status()["chat_latency"] == [model, tool]
    finally:
        restarted.close()
    assert b"Synthetic" not in (tmp_path / "test.ai.db").read_bytes()
