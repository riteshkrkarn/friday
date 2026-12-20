"""Retries can reorder confirmed creations, never expand them."""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


def save(path, titles, stream):
    config = JarvisConfig()
    config.reminders.enabled = config.capture.enabled = False
    config.agent.context_from_memory = False
    engine = MagicMock(engine_id="mock")
    engine.generate.side_effect = [
        {
            "content": "",
            "usage": {},
            "tool_calls": [
                {
                    "id": str(i),
                    "name": "item_store",
                    "arguments": json.dumps({"action": "add", "title": title}),
                }
                for i, title in enumerate(titles)
            ],
        },
        {"content": "Saved.", "usage": {}},
    ]
    agent = NativeOpenHandsAgent(engine, "mock", tools=[ItemStoreTool(str(path))])
    with TestClient(create_app(engine, "mock", agent=agent, config=config)) as c:
        response = c.post(
            "/v1/chat/completions",
            json={
                "request_id": "two-saves",
                "conversation_id": "college",
                "model": "mock",
                "stream": stream,
                "messages": [
                    {"role": "user", "content": "Save two tasks for my internship"}
                ],
            },
        )
    assert response.status_code == 200
    if stream:
        return [
            json.loads(frame.split("data: ")[1])
            for frame in response.text.split("\n\n")
            if frame.startswith("event: tool_result")
        ]
    return response.json()["tool_outcomes"]


@pytest.mark.parametrize("stream", [True, False])
def test_reordered_retry_after_restart_preserves_identity(tmp_path, stream):
    path = tmp_path / "items.db"
    first = ["Submit review", "Check labs"]
    assert len(save(path, first, stream)) == 2
    with ItemStore(str(path)) as store:
        ids = {i.title: i.id for i in store.list_items()}
    for order in (first[::-1], first):
        result = save(path, order, stream)
        assert len(result) == 2
        assert all(r["reused"] and r["status"] == "success" for r in result)
    assert save(path, [first[1], "Changed"], stream)[1]["status"] == "failure"
    with ItemStore(str(path)) as store:
        assert len(store.list_items()) == len(ids) == 2
        store.delete_item(ids[first[1]])
    assert save(path, first[::-1], stream)[0]["status"] == "failure"
    with ItemStore(str(path)) as store:
        assert [i.id for i in store.list_items()] == [ids[first[0]]]


def test_retry_keeps_caller_system_messages_and_memory_even_with_spoofed_fields():
    from openjarvis.server.models import ChatCompletionRequest

    req = ChatCompletionRequest.model_validate(
        {
            "model": "mock",
            "messages": [
                {"role": "system", "content": "Caller rules"},
                {"role": "user", "content": "Save this"},
            ],
            "_retry_system_content": "spoofed",
        }
    )
    assert req.retry_messages()[0]["content"] == "Caller rules"
    req.messages[0].content = "Setup details and personal evidence"
    req._retry_system_content = "Personal evidence"
    assert req.retry_messages()[0]["content"] == "Personal evidence"
    assert req.retry_messages()[1]["content"] == "Save this"
    assert req.messages[0].content == "Setup details and personal evidence"
    assert "_retry_system_content" not in req.model_dump()
