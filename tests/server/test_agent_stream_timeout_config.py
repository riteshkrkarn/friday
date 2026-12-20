"""The agent stream deadline comes from the server configuration."""

import time
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig, load_config
from openjarvis.server.app import create_app
from openjarvis.tools.item_tools import ItemStoreTool


def test_timeout_can_be_loaded_from_toml(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[server]\nagent_stream_timeout_seconds = 300\n", encoding="utf-8")
    assert load_config(path).server.agent_stream_timeout_seconds == 300
    assert JarvisConfig().server.agent_stream_timeout_seconds == 120


@pytest.mark.parametrize("timeout, interrupted", [(0.03, True), (1.0, False)])
def test_configured_timeout_controls_agent_stream(tmp_path, timeout, interrupted):
    engine = MagicMock()
    engine.engine_id = "mock"

    def generate(*args, **kwargs):
        time.sleep(0.15)
        return {"content": "Hello", "tool_calls": [], "usage": {}}

    engine.generate.side_effect = generate
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    config.server.agent_stream_timeout_seconds = timeout
    agent = NativeOpenHandsAgent(
        engine, "test-model", tools=[ItemStoreTool(str(tmp_path / "items.db"))],
    )
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": True,
            "messages": [{"role": "user", "content": "Hello"}],
        })
    assert response.status_code == 200
    assert ('"reason":"timeout"' in response.text) is interrupted
    if not interrupted:
        assert "Hello" in response.text


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), True, "300"])
def test_invalid_deadline_returns_clear_error(timeout):
    from openjarvis.server.routes import _handle_agent_stream

    async def call():
        await _handle_agent_stream(None, "test-model", None, timeout_seconds=timeout)

    import asyncio
    from fastapi import HTTPException

    with pytest.raises(HTTPException, match="positive finite"):
        asyncio.run(call())


def test_nonstream_deadline_preserves_completed_receipt_and_cancels_next_step(tmp_path):
    import threading

    from openjarvis.tools.item_store import ItemStore

    path = str(tmp_path / "items.db")
    release = threading.Event()
    engine = MagicMock(engine_id="mock")

    def generate(messages, **kwargs):
        if engine.generate.call_count > 1:
            release.wait(5)
        return {"content": "", "tool_calls": [{
            "id": "save", "name": "item_store", "arguments": '{"action":"add","title":"Demo"}',
        }]}

    engine.generate.side_effect = generate
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = config.agent.context_from_memory = False
    config.server.agent_stream_timeout_seconds = 0.75
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    try:
        with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
            response = client.post("/v1/chat/completions", json={"model": "test-model",
                "request_id": "deadline", "messages": [{"role": "user", "content": "Save task Demo"}]})
            assert response.status_code == 504
            assert "timed out" in response.json()["detail"]
            with ItemStore(path) as store:
                items = store.list_items()
                assert len(items) == 1 and items[0].id in response.json()["detail"]
    finally:
        release.set()
