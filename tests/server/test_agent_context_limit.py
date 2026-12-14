"""Context limit errors should be actionable and preserve uncertainty."""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.engine._base import EngineContextLengthError
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("saved_first", [False, True])
def test_agent_context_limit_explains_failure_and_possible_action(tmp_path, stream, saved_first):
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    error = EngineContextLengthError("private provider detail")
    if saved_first:
        engine.generate.side_effect = [
            {"content": "", "tool_calls": [{"id": "save", "name": "item_store",
              "arguments": json.dumps({"action": "add", "title": "Test", "item_type": "task"})}], "usage": {}},
            error,
        ]
    else:
        engine.generate.side_effect = error
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Save a task called Test"}],
        })
    assert response.status_code == (200 if stream else 500)
    assert "exceeds the model's context limit" in response.text
    assert "Some actions may already have completed" in response.text
    assert "private provider detail" not in response.text
    with ItemStore(path) as store:
        assert len(store.list_items()) == int(saved_first)


def test_cloud_context_error_is_recognized_but_rate_limit_is_not():
    from openjarvis.server.routes import _agent_error_message

    class ProviderError(Exception):
        def __init__(self, status):
            self.status_code = status
            super().__init__("context_length_exceeded and private provider detail")

    assert "exceeds the model's context limit" in _agent_error_message(ProviderError(400))
    assert "exceeds the model's context limit" not in _agent_error_message(ProviderError(429))
    assert "private provider detail" not in _agent_error_message(ProviderError(400))
