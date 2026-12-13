"""Explicitly identified chat retries must reuse the same item creations."""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


def send_request(path, agent_cls, request_id, *, stream=False, duplicate=False):
    engine = MagicMock()
    engine.engine_id = "mock"
    calls = [{"id": "one", "name": "item_store", "arguments": json.dumps({
        "action": "add", "title": "Demo", "item_type": "task",
    })}]
    if duplicate:
        calls.append({"id": "two", "name": "item_store", "arguments": json.dumps({
            "action": "add", "title": "Demo", "item_type": "task", "allow_duplicate": True,
        })})
    engine.generate.side_effect = [
        {"content": "", "tool_calls": calls, "usage": {}},
        {"content": "Saved.", "tool_calls": [], "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = agent_cls(engine, "test-model", tools=[ItemStoreTool(path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        return client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "request_id": request_id,
            "messages": [{"role": "user", "content": "Save my task"}],
        })


@pytest.mark.parametrize("agent_cls", [NativeOpenHandsAgent, OrchestratorAgent])
@pytest.mark.parametrize("stream", [False, True])
def test_retries_reuse_creation_across_agent_and_server_restarts(tmp_path, agent_cls, stream):
    path = str(tmp_path / "items.db")
    first = send_request(path, agent_cls, "request-1", stream=stream)
    retry = send_request(path, agent_cls, "request-1", stream=stream)
    intentional = send_request(path, agent_cls, "request-2", stream=stream)
    assert first.status_code == retry.status_code == intentional.status_code == 200
    if stream:
        frames = [frame for frame in retry.text.split("\n\n") if frame.startswith("event: tool_result\n")]
        outcomes = [json.loads(frame.split("\ndata: ", 1)[1]) for frame in frames]
    else:
        outcomes = retry.json()["tool_outcomes"]
    assert len(outcomes) == 1 and outcomes[0]["reused"] is True
    with ItemStore(path) as store:
        assert len(store.list_items()) == 2


def test_explicit_duplicates_survive_retries_without_multiplying(tmp_path):
    path = str(tmp_path / "items.db")
    first = send_request(path, NativeOpenHandsAgent, "request-1", duplicate=True)
    retry = send_request(path, NativeOpenHandsAgent, "request-1", duplicate=True)
    assert first.status_code == retry.status_code == 200
    assert [entry["reused"] for entry in retry.json()["tool_outcomes"]] == [True, True]
    with ItemStore(path) as store:
        assert len(store.list_items()) == 2


def test_deleted_item_is_not_recreated_by_retry(tmp_path):
    path = str(tmp_path / "items.db")
    send_request(path, NativeOpenHandsAgent, "request-1")
    with ItemStore(path) as store:
        assert store.delete_item(store.list_items()[0].id)
    retry = send_request(path, NativeOpenHandsAgent, "request-1")
    assert "could not confirm" in retry.text
    with ItemStore(path) as store:
        assert store.list_items() == []
