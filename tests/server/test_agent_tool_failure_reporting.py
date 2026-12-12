"""Agent chat must not report unverified success when tools fail."""

import asyncio
import json
import threading
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


@pytest.mark.parametrize("agent_cls", [NativeOpenHandsAgent, OrchestratorAgent])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("valid_date", [False, True])
def test_agent_chat_checks_item_tool_results(tmp_path, agent_cls, stream, valid_date):
    db_path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {
            "content": "",
            "tool_calls": [{
                "id": "call-1",
                "name": "item_store",
                "arguments": json.dumps({
                    "action": "add",
                    "title": "Demo",
                    "item_type": "task",
                    "due_date": "2030-01-02" if valid_date else "invalid",
                }),
            }],
            "usage": {},
        },
        {"content": "Saved successfully.", "tool_calls": [], "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = agent_cls(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "test-model",
                "messages": [{"role": "user", "content": "Save my task."}],
                "stream": stream,
            },
        )
    assert response.status_code == 200
    with ItemStore(db_path) as store:
        assert len(store.list_items()) == int(valid_date)
    if valid_date:
        assert "Saved successfully." in response.text
    else:
        assert "Saved successfully." not in response.text
        assert "could not confirm" in response.text
        assert "item_store" in response.text
        assert "Due date must be a valid date" in response.text
    if stream:
        outcome_lines = [
            line.removeprefix("data: ") for line in response.text.splitlines()
            if line.startswith('data: {"tool"')
        ]
        outcomes = [json.loads(line) for line in outcome_lines]
    else:
        outcomes = response.json()["tool_outcomes"]
    assert outcomes == [{
        "tool": "item_store",
        "status": "success" if valid_date else "failure",
        "reused": False,
    }]


@pytest.mark.parametrize("agent_cls", [NativeOpenHandsAgent, OrchestratorAgent])
@pytest.mark.parametrize("stream", [False, True])
def test_repeated_agent_creates_make_one_item(tmp_path, agent_cls, stream):
    db_path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    arguments = json.dumps({"action": "add", "title": "Demo", "item_type": "task"})
    calls = [
        {"id": "call-1", "name": "item_store", "arguments": arguments},
        {"id": "call-2", "name": "item_store", "arguments": arguments},
    ]
    engine.generate.side_effect = [
        {"content": "", "tool_calls": calls, "usage": {}},
        {"content": "Saved.", "tool_calls": [], "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = agent_cls(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "test-model",
                "messages": [{"role": "user", "content": "Save my task."}],
                "stream": stream,
            },
        )
    assert response.status_code == 200
    with ItemStore(db_path) as store:
        assert len(store.list_items()) == 1
    if stream:
        outcomes = [
            json.loads(line.removeprefix("data: "))
            for line in response.text.splitlines()
            if line.startswith('data: {"tool"')
        ]
    else:
        outcomes = response.json()["tool_outcomes"]
    assert sorted(outcome["reused"] for outcome in outcomes) == [False, True]


@pytest.mark.parametrize("stream", [False, True])
def test_error_after_action_warns_before_retry(tmp_path, monkeypatch, stream):
    from openjarvis.server import routes

    db_path = str(tmp_path / "items.db")

    def action_then_error(*args, **kwargs):
        with ItemStore(db_path) as store:
            store.add_item("Already saved", "task")
        raise RuntimeError("private failure details")

    monkeypatch.setattr(routes, "_handle_agent", action_then_error)
    engine = MagicMock()
    engine.engine_id = "mock"
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model",
            "messages": [{"role": "user", "content": "Save my task"}],
            "stream": stream,
        })
    assert response.status_code == (200 if stream else 500)
    assert "action may already have completed" in response.text
    assert "Check your results before retrying" in response.text
    assert "private failure details" not in response.text
    with ItemStore(db_path) as store:
        assert len(store.list_items()) == 1


def test_stream_timeout_prevents_later_tool_calls(tmp_path, monkeypatch):
    from openjarvis.server import routes

    monkeypatch.setattr(routes, "_AGENT_STREAM_TIMEOUT_SECONDS", 0.1)
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    engine = MagicMock()
    engine.engine_id = "mock"
    db_path = str(tmp_path / "items.db")
    calls = 0

    def delayed_response(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            release.wait(timeout=5)
            return {
                "content": "",
                "tool_calls": [{
                    "id": "late",
                    "name": "item_store",
                    "arguments": json.dumps({"action": "add", "title": "Late"}),
                }],
                "usage": {},
            }
        finished.set()
        return {"content": "Done", "tool_calls": [], "usage": {}}

    engine.generate.side_effect = delayed_response
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/v1/chat/completions",
                json={
                    "model": "test-model",
                    "messages": [{"role": "user", "content": "Save my task."}],
                    "stream": True,
                },
            )
            assert started.is_set()
            assert "Some actions may still be running" in response.text
            assert "Check your results before retrying" in response.text
            release.set()
            assert finished.wait(timeout=5)
    finally:
        release.set()
    with ItemStore(db_path) as store:
        assert store.list_items() == []


@pytest.mark.asyncio
async def test_stream_disconnect_prevents_later_tool_calls(tmp_path):
    from openjarvis.server.models import ChatCompletionRequest
    from openjarvis.server.routes import _handle_agent_stream

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    calls = 0

    def delayed_response(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            release.wait(timeout=5)
            return {
                "content": "",
                "tool_calls": [{
                    "id": "late",
                    "name": "item_store",
                    "arguments": json.dumps({"action": "add", "title": "Late"}),
                }],
                "usage": {},
            }
        finished.set()
        return {"content": "Stopped", "tool_calls": [], "usage": {}}

    engine.generate.side_effect = delayed_response
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    request = ChatCompletionRequest(
        model="test-model",
        messages=[{"role": "user", "content": "Save my task"}],
        stream=True,
    )
    response = await _handle_agent_stream(agent, "test-model", request)
    iterator = response.body_iterator
    await anext(iterator)
    task = asyncio.create_task(anext(iterator))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()
        assert await asyncio.to_thread(finished.wait, 5)
    finally:
        release.set()
    with ItemStore(path) as store:
        assert store.list_items() == []
