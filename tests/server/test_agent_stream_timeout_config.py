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
