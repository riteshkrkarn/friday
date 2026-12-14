"""Narrow first-turn lookups use the item tool without bypassing instructions."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


@pytest.mark.parametrize("stream", [False, True])
def test_explicit_open_task_lookup_uses_tool_without_model(tmp_path, stream):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        store.add_item("Open task", "task")
        store.add_item("Completed task", "task", status="done")
        store.add_item("Open project", "project")
    engine = MagicMock()
    engine.engine_id = "mock"
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "List my tasks with status open"}],
        })
    assert response.status_code == 200
    assert "Open task" in response.text
    assert "Completed task" not in response.text
    assert "Open project" not in response.text
    engine.generate.assert_not_called()


@pytest.mark.parametrize("prior", [
    [{"role": "system", "content": "Answer in French."}],
    [{"role": "user", "content": "Answer in French."},
     {"role": "assistant", "content": "D'accord."}],
])
def test_lookup_with_instructions_uses_model(tmp_path, prior):
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "Model answer", "tool_calls": [], "usage": {}}
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(str(tmp_path / "items.db"))])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "messages": prior + [
                {"role": "user", "content": "List my tasks with status open"},
            ],
        })
    assert response.status_code == 200
    engine.generate.assert_called_once()
