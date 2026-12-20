"""Configured failover must preserve output and respect provider boundaries."""

from collections.abc import AsyncIterator
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from openjarvis.engine._base import EngineConnectionError
from openjarvis.engine._stubs import InferenceEngine, StreamChunk
from openjarvis.engine.multi import MultiEngine
from openjarvis.engine.nim import NIMEngine
from openjarvis.server.app import create_app


class FakeEngine(InferenceEngine):
    def __init__(self, model, *, error=None, partial=False):
        self.model = model
        self.error = error
        self.partial = partial
        self.calls = []

    def list_models(self):
        return [self.model]

    def health(self):
        return True

    def generate(self, messages, *, model, **kwargs):
        self.calls.append(model)
        if self.error:
            raise self.error
        return {"content": "fallback answer", "usage": {}}

    async def stream(self, messages, *, model, **kwargs) -> AsyncIterator[str]:
        self.calls.append(model)
        if self.partial:
            yield "partial"
        if self.error:
            raise self.error
        yield "fallback answer"

    async def stream_full(self, messages, *, model, **kwargs):
        async for token in self.stream(messages, model=model, **kwargs):
            yield StreamChunk(content=token)


@pytest.fixture
def engines():
    primary = FakeEngine("nim-model", error=EngineConnectionError("offline"))
    fallback = FakeEngine("groq/model")
    router = MultiEngine(
        [("nim", primary), ("cloud", fallback)],
        fallbacks=[("nim-model", "nim"), ("groq/model", "cloud")],
    )
    return router, primary, fallback


def test_generate_uses_explicit_fallback_and_reports_model(engines):
    router, primary, fallback = engines
    result = router.generate([], model="nim-model")
    assert result["content"] == "fallback answer"
    assert result["model"] == "groq/model"
    assert primary.calls == ["nim-model"]
    assert fallback.calls == ["groq/model"]


def test_agent_fallback_keeps_completed_tool_result():
    """A provider failure on the next step must not repeat a completed tool."""
    from openjarvis.agents.native_openhands import NativeOpenHandsAgent
    from openjarvis.core.types import Role, ToolResult
    from openjarvis.tools._stubs import BaseTool, ToolSpec

    class Lookup(BaseTool):
        tool_id = "lookup"
        calls = 0

        @property
        def spec(self):
            return ToolSpec(name="lookup", description="Read a fact", parameters={"type": "object", "properties": {}})

        def execute(self, **kwargs):
            self.calls += 1
            return ToolResult(tool_name="lookup", content="synthetic finding", success=True)

    class Primary(FakeEngine):
        def generate(self, messages, *, model, **kwargs):
            self.calls.append(model)
            if len(self.calls) == 1:
                return {"content": "", "usage": {}, "tool_calls": [
                    {"id": "lookup-1", "name": "lookup", "arguments": "{}"}
                ]}
            raise EngineConnectionError("offline")

    class Fallback(FakeEngine):
        def generate(self, messages, *, model, **kwargs):
            self.received = list(messages)
            return super().generate(messages, model=model, **kwargs)

    primary, fallback = Primary("primary"), Fallback("fallback")
    router = MultiEngine(
        [("one", primary), ("two", fallback)],
        fallbacks=[("primary", "one"), ("fallback", "two")],
    )
    tool = Lookup()
    result = NativeOpenHandsAgent(router, "primary", tools=[tool]).run("Find the fact")

    assert result.content == "fallback answer"
    assert tool.calls == 1
    assert any(m.role == Role.USER and m.text == "Find the fact" for m in fallback.received)
    assert any(m.role == Role.TOOL and m.text == "synthetic finding" for m in fallback.received)


def test_does_not_retry_bad_requests_or_unconfigured_models(engines):
    router, primary, fallback = engines
    request = httpx.Request("POST", "https://example.invalid")
    primary.error = httpx.HTTPStatusError(
        "bad request", request=request, response=httpx.Response(400, request=request)
    )
    with pytest.raises(httpx.HTTPStatusError):
        router.generate([], model="nim-model")
    with pytest.raises(ValueError):
        router.generate([], model="other-model")
    assert not fallback.calls


@pytest.mark.parametrize("failure", [False, True])
def test_cancelled_inference_never_returns_or_starts_a_fallback(failure):
    from openjarvis.engine.cancellation import set_inference_cancel_event, reset_inference_cancel_event

    cancelled = threading.Event()

    class CancelledPrimary(FakeEngine):
        def generate(self, messages, *, model, **kwargs):
            self.calls.append(model)
            cancelled.set()
            if failure:
                raise EngineConnectionError("offline")
            return {"content": "late answer", "usage": {}}

    primary, fallback = CancelledPrimary("primary"), FakeEngine("fallback")
    router = MultiEngine([("one", primary), ("two", fallback)],
                         fallbacks=[("primary", "one"), ("fallback", "two")])
    token = set_inference_cancel_event(cancelled)
    try:
        with pytest.raises(RuntimeError, match="stopped"):
            router.generate([], model="primary")
    finally:
        reset_inference_cancel_event(token)
    assert not fallback.calls


def test_agent_timeout_does_not_start_another_provider_after_late_failure(tmp_path):
    from openjarvis.agents.native_openhands import NativeOpenHandsAgent
    from openjarvis.core.config import JarvisConfig
    from openjarvis.tools.item_tools import ItemStoreTool

    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    class SlowPrimary(FakeEngine):
        def generate(self, messages, *, model, **kwargs):
            self.calls.append(model)
            started.set()
            release.wait(timeout=5)
            raise EngineConnectionError("offline")

    primary, fallback = SlowPrimary("primary"), FakeEngine("fallback")
    router = MultiEngine([("one", primary), ("two", fallback)],
                         fallbacks=[("primary", "one"), ("fallback", "two")])
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    config.server.agent_stream_timeout_seconds = 0.2
    agent = NativeOpenHandsAgent(router, "primary", tools=[ItemStoreTool(str(tmp_path / "items.db"))])
    original_run = agent.run

    def observed_run(*args, **kwargs):
        try:
            return original_run(*args, **kwargs)
        finally:
            finished.set()

    agent.run = observed_run
    try:
        with TestClient(create_app(router, "primary", agent=agent, config=config)) as client:
            response = client.post("/v1/chat/completions", json={"model": "primary", "stream": True,
                                   "messages": [{"role": "user", "content": "Hello"}]})
            assert started.is_set() and '"reason":"timeout"' in response.text
            release.set()
            assert finished.wait(timeout=5)
        assert not fallback.calls
    finally:
        release.set()


@pytest.mark.asyncio
async def test_stream_fallback_occurs_only_before_output(engines):
    router, primary, fallback = engines
    result = [token async for token in router.stream([], model="nim-model")]
    assert result == ["fallback answer"]
    assert router.active_model() == "groq/model"
    primary.partial = True
    fallback.calls.clear()
    with pytest.raises(EngineConnectionError):
        _ = [token async for token in router.stream([], model="nim-model")]
    assert not fallback.calls


@pytest.mark.asyncio
async def test_rich_stream_uses_fallback(engines):
    router, _, fallback = engines
    chunks = [chunk async for chunk in router.stream_full([], model="nim-model")]
    assert chunks[0].content == "fallback answer"
    assert fallback.calls == ["groq/model"]


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["stream", "stream_full"])
@pytest.mark.parametrize("status", [400, 429, 503])
async def test_nim_stream_errors_route_to_fallback_only_when_retryable(
    respx_mock, monkeypatch, method, status
):
    respx_mock.post("https://nim.test/v1/chat/completions").mock(
        return_value=httpx.Response(status)
    )
    primary = NIMEngine(host="https://nim.test")
    monkeypatch.setattr(primary, "list_models", lambda: ["nim-model"])
    fallback = FakeEngine("groq/model")
    router = MultiEngine(
        [("nim", primary), ("cloud", fallback)],
        fallbacks=[("nim-model", "nim"), ("groq/model", "cloud")],
    )
    try:
        if status == 400:
            with pytest.raises(httpx.HTTPStatusError) as error:
                _ = [chunk async for chunk in getattr(router, method)([], model="nim-model")]
            assert error.value.response.status_code == 400
            assert not fallback.calls
        else:
            chunks = [chunk async for chunk in getattr(router, method)([], model="nim-model")]
            content = chunks[0] if method == "stream" else chunks[0].content
            assert content == "fallback answer"
            assert fallback.calls == ["groq/model"]
            assert router.active_model() == "groq/model"
    finally:
        primary.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["generate", "stream", "stream_full"])
@pytest.mark.parametrize("status,detail,available", [
    (400, "Function id '12345678-1234-1234-1234-123456789abc': DEGRADED function cannot be invoked", False),
    (410, "This model has been retired", False),
    (400, "Bad parameter in prompt: DEGRADED function cannot be invoked", True),
])
async def test_nim_unavailable_deployments_only(respx_mock, monkeypatch, method, status, detail, available):
    respx_mock.post("https://nim.test/v1/chat/completions").mock(
        return_value=httpx.Response(status, json={"detail": detail})
    )
    primary = NIMEngine(host="https://nim.test")
    monkeypatch.setattr(primary, "list_models", lambda: ["nim-model"])
    fallback = FakeEngine("groq/model")
    router = MultiEngine([("nim", primary), ("cloud", fallback)],
                         fallbacks=[("nim-model", "nim"), ("groq/model", "cloud")])

    async def run():
        if method == "generate":
            return router.generate([], model="nim-model")["content"]
        chunks = [chunk async for chunk in getattr(router, method)([], model="nim-model")]
        return chunks[0] if method == "stream" else chunks[0].content

    try:
        if available:
            with pytest.raises(httpx.HTTPStatusError):
                await run()
            assert not fallback.calls
        else:
            assert await run() == "fallback answer"
            assert fallback.calls == ["groq/model"]
    finally:
        primary.close()


def test_chat_api_reports_fallback_model_in_stream(engines):
    router, _, _ = engines
    app = create_app(router, "nim-model")
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "nim-model",
                "stream": True,
                "messages": [{"role": "user", "content": "hello"}],
            },
        )
    assert response.status_code == 200
    assert "fallback answer" in response.text
    assert '"model":"groq/model"' in response.text


def test_agent_chat_reports_fallback_model(engines):
    from openjarvis.agents._stubs import AgentResult

    router, _, _ = engines

    class FakeAgent:
        _engine = router
        _model = "nim-model"
        _tools = [object()]

        def run(self, text, context=None):
            result = self._engine.generate([], model=self._model)
            return AgentResult(content=result["content"])

    app = create_app(router, "nim-model", agent=FakeAgent())
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "nim-model",
                "stream": True,
                "messages": [{"role": "user", "content": "hello"}],
            },
        )
    assert response.status_code == 200
    assert "fallback answer" in response.text
    assert '"model":"groq/model"' in response.text


def test_late_provider_cannot_block_or_act_in_the_next_request(tmp_path):
    from openjarvis.agents.native_openhands import NativeOpenHandsAgent
    from openjarvis.core.config import JarvisConfig
    from openjarvis.tools.item_store import ItemStore
    from openjarvis.tools.item_tools import ItemStoreTool

    release, started = threading.Event(), threading.Event()

    class Primary(FakeEngine):
        def generate(self, messages, **kwargs):
            if messages[-1].text == "Slow request":
                started.set()
                release.wait(5)
                return {"content": "", "tool_calls": [{"id": "late", "name": "item_store",
                        "arguments": '{"action":"add","title":"Late"}'}]}
            raise EngineConnectionError("offline")

    router = MultiEngine([("one", Primary("primary")), ("two", FakeEngine("fallback"))],
                         fallbacks=[("primary", "one"), ("fallback", "two")])
    path = str(tmp_path / "items.db")
    agent = NativeOpenHandsAgent(router, "primary", tools=[ItemStoreTool(path)])
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = config.agent.context_from_memory = False
    config.server.agent_stream_timeout_seconds = 0.5
    try:
        with TestClient(create_app(router, "primary", agent=agent, config=config)) as client:
            def send(text):
                return client.post("/v1/chat/completions", json={"model": "primary", "stream": True,
                    "messages": [{"role": "user", "content": text}]})

            assert '"reason":"timeout"' in send("Slow request").text
            assert started.is_set()
            reply = send("Next request")
            assert "fallback answer" in reply.text and '"model":"fallback"' in reply.text
    finally:
        release.set()
    with ItemStore(path) as store:
        assert not store.list_items()
