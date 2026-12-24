"""Narrow first-turn lookups use the item tool without bypassing instructions."""

from unittest.mock import MagicMock
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.config import JarvisConfig, MemoryFilesConfig, SystemPromptConfig
from friday.prompt.builder import SystemPromptBuilder
from friday.server.app import create_app
from friday.tools.item_store import ItemStore
from friday.tools.item_tools import ItemStoreTool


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


@pytest.mark.parametrize("query,expected,excluded", [
    ("Show my tasks", ("Open task", "Done task"), ("Project",)),
    ("List my open tasks", ("Open task",), ("Done task", "Project")),
    ("Show completed tasks", ("Done task",), ("Open task", "Project")),
    ("What are my open tasks?", ("Open task",), ("Done task", "Project")),
    ("Which are my completed tasks?", ("Done task",), ("Open task", "Project")),
    ("What are my projects?", ("Project",), ("Open task", "Done task")),
])
def test_common_first_turn_task_filters_are_direct(tmp_path, query, expected, excluded):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        store.add_item("Open task", "task")
        store.add_item("Done task", "task", status="done")
        store.add_item("Project", "project")
    engine = MagicMock()
    engine.engine_id = "mock"
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "messages": [{"role": "user", "content": query}],
        })
    assert response.status_code == 200
    assert all(value in response.text for value in expected)
    assert all(value not in response.text for value in excluded)
    engine.generate.assert_not_called()


@pytest.mark.parametrize("zone,expected,excluded,stream,question", [
    ("UTC", "UTC deadline", "India deadline", False, "What's due tomorrow?"),
    ("Asia/Kolkata", "India deadline", "UTC deadline", True, "What's due tomorrow?"),
    ("UTC", "UTC deadline", "India deadline", True, "Which of my items are due tomorrow?"),
])
def test_due_lookup_uses_caller_zone_and_combines_active_items(tmp_path, monkeypatch, zone, expected, excluded, stream, question):
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 1, 23, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr("friday.agents.native_openhands.datetime", FrozenDatetime)
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        store.add_item("UTC deadline", "task", due_date="2026-01-02")
        store.add_item("India deadline", "project", due_date="2026-01-03", status="in_progress")
        store.add_item("Completed item", "task", due_date="2026-01-03", status="done")
    engine = MagicMock()
    engine.engine_id = "mock"
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", headers={"X-OpenJarvis-Timezone": zone}, json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": question}],
        })
    assert response.status_code == 200
    assert expected in response.text and excluded not in response.text
    assert "Completed item" not in response.text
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


@pytest.mark.parametrize("customization", ["none", "prefix", "persona", "template"])
def test_server_prompt_builder_allows_only_default_direct_lookup(tmp_path, customization):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        store.add_item("Open task", "task")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "Model answer", "usage": {}}
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    soul_path = tmp_path / "soul.md"
    if customization == "persona":
        soul_path.write_text("Answer in French", encoding="utf-8")
    builder = SystemPromptBuilder(
        agent_template="Answer in French" if customization == "template" else config.agent.default_system_prompt,
        memory_files_config=MemoryFilesConfig(soul_path=str(soul_path), memory_path="", user_path=""),
        system_prompt_config=SystemPromptConfig(prefix="Answer in French" if customization == "prefix" else ""),
    )
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)], prompt_builder=builder)
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "messages": [{"role": "user", "content": "List my open tasks"}],
        })
    assert response.status_code == 200
    if customization != "none":
        engine.generate.assert_called_once()
        assert "Model answer" in response.text
    else:
        engine.generate.assert_not_called()
        assert "Open task" in response.text
