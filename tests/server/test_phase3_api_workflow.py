"""Phase III: exercise chat and Today against the same item database.

The model is scripted so these tests check the API and action safeguards,
not whether a cloud model independently chooses the right tool.
"""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server import item_routes
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


def _tool_call(action, **arguments):
    return {
        "content": "",
        "tool_calls": [{
            "id": "call-1", "name": "item_store",
            "arguments": json.dumps({"action": action, **arguments}),
        }],
        "usage": {},
    }


def _answer(text="Done."):
    return {"content": text, "tool_calls": [], "usage": {}}


@pytest.fixture
def api(tmp_path, monkeypatch):
    path = str(tmp_path / "items.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(path))
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    engine = MagicMock()
    engine.engine_id = "scripted"
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        yield client, engine


@pytest.mark.parametrize("stream", [False, True])
def test_chat_create_retry_and_today_status_share_one_item(api, stream):
    client, engine = api
    call = _tool_call("add", title="Prepare launch notes", item_type="task")
    engine.generate.side_effect = [call, _answer(), call, _answer()]
    request = {
        "model": "test-model", "stream": stream, "request_id": "launch-notes-1",
        "messages": [{"role": "user", "content": "Create a task called Prepare launch notes"}],
    }
    first = client.post("/v1/chat/completions", json=request)
    retry = client.post("/v1/chat/completions", json=request)
    assert first.status_code == retry.status_code == 200
    if stream:
        assert "event: tool_call_start" in first.text
        assert '"status": "success"' in first.text
        assert '"reused": true' in retry.text
    else:
        assert first.json()["tool_outcomes"][0]["status"] == "success"
        assert retry.json()["tool_outcomes"][0]["reused"] is True

    items = client.get("/v1/items").json()["items"]
    assert len(items) == 1
    assert items[0]["title"] == "Prepare launch notes"
    item_id = items[0]["id"]
    assert client.patch(f"/v1/items/{item_id}", json={"status": "done"}).status_code == 200
    assert client.get("/v1/items").json()["items"][0]["status"] == "done"
    assert client.delete(f"/v1/items/{item_id}").status_code == 200
    assert client.get("/v1/items").json()["items"] == []


def test_ambiguous_chat_update_cannot_change_either_duplicate(api):
    client, engine = api
    item = {"title": "Prepare demo", "item_type": "task"}
    first = client.post("/v1/items", json=item).json()
    second = client.post("/v1/items", json=item).json()
    assert first["id"] != second["id"]
    engine.generate.side_effect = [
        _tool_call("update", id=first["id"], status="done"),
        _answer("Done."),
    ]
    response = client.post("/v1/chat/completions", json={
        "model": "test-model",
        "messages": [{"role": "user", "content": 'Mark "Prepare demo" done.'}],
    })
    assert response.status_code == 200
    assert "multiple" in response.text.lower() or "more than one" in response.text.lower()
    assert {entry["status"] for entry in client.get("/v1/items").json()["items"]} == {"open"}
