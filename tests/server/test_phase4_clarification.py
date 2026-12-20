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
@pytest.mark.parametrize("prompt", ["Mark it done", "Please delete that task.", "Mark my task done", "Delete the project"])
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


@pytest.mark.parametrize("stream", [False, True])
def test_titleless_first_turn_task_capture_asks_before_saving(tmp_path, stream):
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Save my task"}],
        })
    assert response.status_code == 200
    assert "What should I call the task?" in response.text
    engine.generate.assert_not_called()
    with ItemStore(path) as store:
        assert store.list_items() == []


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


def test_titleless_capture_with_prior_user_context_still_reaches_agent(tmp_path):
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "Please confirm the details.", "usage": {}}
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(str(tmp_path / "items.db"))])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={"model": "test-model", "messages": [
            {"role": "user", "content": "I need to prepare my presentation."},
            {"role": "assistant", "content": "Would you like to save it?"},
            {"role": "user", "content": "Save my task"},
        ]})
    assert response.status_code == 200
    engine.generate.assert_called_once()


def test_titleless_capture_with_caller_instruction_still_reaches_agent(tmp_path):
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "De quelle tâche s'agit-il ?", "usage": {}}
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(str(tmp_path / "items.db"))])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={"model": "test-model", "messages": [
            {"role": "system", "content": "Respond in French."},
            {"role": "user", "content": "Save my task"},
        ]})
    assert response.status_code == 200
    engine.generate.assert_called_once()


@pytest.mark.parametrize("stream", [False, True])
def test_bare_deadline_reminder_explains_limit_and_asks_for_details(tmp_path, stream):
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Remind me before the deadline"}],
        })
    assert response.status_code == 200
    assert "can't schedule a specific reminder" in response.text
    assert "Which task and deadline" in response.text
    engine.generate.assert_not_called()
    with ItemStore(path) as store:
        assert store.list_items() == []


def test_deadline_reminder_with_prior_context_still_reaches_agent(tmp_path):
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "I cannot schedule that reminder.", "usage": {}}
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(str(tmp_path / "items.db"))])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={"model": "test-model", "messages": [
            {"role": "user", "content": "The deadline for Alpha is next week."},
            {"role": "assistant", "content": "Understood."},
            {"role": "user", "content": "Remind me before the deadline"},
        ]})
    assert response.status_code == 200
    engine.generate.assert_called_once()


def test_deadline_reminder_with_caller_system_instruction_uses_agent(tmp_path):
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "Je ne peux pas programmer ce rappel.", "usage": {}}
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(str(tmp_path / "items.db"))])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={"model": "test-model", "messages": [
            {"role": "system", "content": "Answer in French."},
            {"role": "user", "content": "Remind me before the deadline"},
        ]})
    assert response.status_code == 200
    engine.generate.assert_called_once()
    assert "Je ne peux pas" in response.text
