"""Ask before an item write when a first turn has no identifiable target."""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("prompt", ["Mark it done", "Please delete that task."])
def test_ambiguous_first_turn_asks_without_running_the_agent(tmp_path, stream, prompt):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        original = store.add_item("Actual task", "task")
    engine = MagicMock()
    engine.engine_id = "mock"
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": prompt}],
        })
    assert response.status_code == 200
    assert "Which item do you mean?" in response.text
    engine.generate.assert_not_called()
    with ItemStore(path) as store:
        assert store.get_item(original.id).status == "open"


def test_followup_with_prior_user_context_still_reaches_agent(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        item = store.add_item("Actual task", "task")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "update", "name": "item_store",
          "arguments": json.dumps({"action": "update", "id": item.id, "status": "done"})}], "usage": {}},
        {"content": "Updated.", "tool_calls": [], "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "messages": [
                {"role": "user", "content": "I am working on Actual task."},
                {"role": "assistant", "content": "What should I do with it?"},
                {"role": "user", "content": "Mark it done"},
            ],
        })
    assert response.status_code == 200
    assert engine.generate.call_count == 2
    with ItemStore(path) as store:
        assert store.get_item(item.id).status == "done"
