"""Confirmed action receipts are scoped, bounded and contain minimal data."""

import hashlib
import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.config import JarvisConfig
from friday.core.types import ToolCall
from friday.tools._stubs import ToolExecutor
from friday.tools.item_store import ItemStore
from friday.tools.item_tools import ItemStoreTool
from friday.server.app import create_app


def test_confirmed_item_action_creates_private_scoped_receipt(tmp_path):
    path = str(tmp_path / "items.db")
    scope = hashlib.sha256(b"request-id").hexdigest()
    with ItemStore(path) as store:
        store.begin_chat_attempt(scope, "first")
    executor = ToolExecutor([ItemStoreTool(path)])
    executor._request_id = "request-id"
    executor._request_scope = scope
    executor._request_attempt_id = "first"
    executor._request_fingerprint = "fingerprint"
    executor._request_journal_path = path
    executor.begin_session(["Create a task"])
    result = executor.execute(ToolCall("save", "item_store", json.dumps({
        "action": "add", "title": "Private task", "notes": "Private notes",
    })))
    assert result.success
    item_id = json.loads(result.content)["id"]
    with ItemStore(path) as store:
        assert store.get_prior_action_receipts(scope, "first", "fingerprint") == []
        store.begin_chat_attempt(scope, "second")
        assert store.get_prior_action_receipts(scope, "second", "fingerprint") == [("add", item_id, "open")]
        assert store.get_prior_action_receipts(scope, "second", "other") == []
        assert not store.save_chat_action_receipt(scope, "first", "fingerprint", "delete", item_id)
        row = store._conn.execute("SELECT * FROM chat_action_receipts").fetchone()
        assert "Private task" not in str(tuple(row))
        assert "Private notes" not in str(tuple(row))
        store._conn.execute("UPDATE chat_action_receipts SET expires_at = '2000-01-01'")
        store._conn.commit()
        assert store.get_prior_action_receipts(scope, "second", "fingerprint") == []


def test_custom_item_tool_cannot_publish_a_verified_action_result(tmp_path):
    class CustomItemTool(ItemStoreTool):
        pass

    executor = ToolExecutor([CustomItemTool(str(tmp_path / "items.db"))])
    seen = []
    executor._item_result_callback = seen.append
    result = executor.execute(ToolCall("save", "item_store", json.dumps({
        "action": "add", "title": "Custom tool item",
    })))
    assert result.success
    assert seen == []


@pytest.mark.parametrize("custom_tool", [False, True])
def test_retry_gives_model_historical_receipt_without_repeating_action(tmp_path, custom_tool):
    path = str(tmp_path / "items.db")
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    first = MagicMock()
    first.engine_id = "mock"
    first.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "save", "name": "item_store",
         "arguments": json.dumps({"action": "add", "title": "Register", "item_type": "task"})}], "usage": {}},
        RuntimeError("provider failed"),
    ]
    request = {"model": "test-model", "request_id": "resume-action",
               "messages": [{"role": "user", "content": "Create a task called Register"}]}
    agent = NativeOpenHandsAgent(first, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(first, "test-model", agent=agent, config=config)) as client:
        assert client.post("/v1/chat/completions", json=request).status_code == 500
    second = MagicMock()
    second.engine_id = "mock"
    second.generate.return_value = {"content": "Done.", "usage": {}}
    class CustomItemTool(ItemStoreTool):
        pass

    tool = CustomItemTool(path) if custom_tool else ItemStoreTool(path)
    agent = NativeOpenHandsAgent(second, "test-model", tools=[tool])
    with TestClient(create_app(second, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json=request)
    assert response.status_code == 200
    if custom_tool:
        assert "could not confirm" in response.text.lower()
    else:
        assert "Done." in response.text
    with ItemStore(path) as store:
        items = store.list_items()
        assert len(items) == 1
    prompt = second.generate.call_args.args[0]
    assert any("historical receipts" in message.text and items[0].id in message.text for message in prompt)


@pytest.mark.parametrize("stream", [False, True])
def test_retry_failure_reports_confirmed_prior_action(tmp_path, stream):
    path = str(tmp_path / "items.db")
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "save", "name": "item_store",
         "arguments": json.dumps({"action": "add", "title": "Register"})}], "usage": {}},
        RuntimeError("offline"),
    ]
    request = {"model": "test-model", "stream": stream, "request_id": "action-error",
               "messages": [{"role": "user", "content": "Create a task called Register"}]}
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        first_response = client.post("/v1/chat/completions", json=request)
    with ItemStore(path) as store:
        item_id = store.list_items()[0].id
    assert "The item store reported these results" in first_response.text
    assert item_id in first_response.text
    replacement = MagicMock()
    replacement.engine_id = "mock"
    replacement.generate.side_effect = RuntimeError("still offline")
    agent = NativeOpenHandsAgent(replacement, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(replacement, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json=request)
    assert response.status_code == (200 if stream else 500)
    assert "Confirmed actions from the earlier attempt" in response.text
    assert item_id in response.text
    assert "current state may have changed" in response.text


@pytest.mark.parametrize("stream", [False, True])
def test_read_only_calls_do_not_displace_action_receipt_on_error(tmp_path, stream):
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    calls = [{"id": f"read-{index}", "name": "item_store",
              "arguments": json.dumps({"action": "list"})} for index in range(32)]
    calls.append({"id": "save", "name": "item_store",
                  "arguments": json.dumps({"action": "add", "title": "Register"})})
    engine.generate.side_effect = [
        {"content": "", "tool_calls": calls, "usage": {}}, RuntimeError("offline"),
    ]
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    limiter = MagicMock()
    limiter.check.return_value = (True, 0)
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)], rate_limiter=limiter)
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={"model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Create a task called Register"}]})
    with ItemStore(path) as store:
        items = store.list_items()
        assert items, response.text
        item_id = items[0].id
    assert "The item store reported these results" in response.text
    assert item_id in response.text


def test_retry_does_not_treat_changed_item_as_still_completed(tmp_path, monkeypatch):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        item = store.add_item("Alpha", "task")
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "change", "name": "item_store",
         "arguments": json.dumps({"action": "update", "id": item.id, "status": "done"})}], "usage": {}},
        RuntimeError("offline"),
    ]
    request = {"model": "test-model", "request_id": "changed-after-action",
               "messages": [{"role": "user", "content": "Mark task Alpha done"}]}
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    # Force the model-assisted path so the simulated post-write outage still occurs.
    monkeypatch.setattr(agent, "_can_direct_lookup", lambda: False)
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        assert client.post("/v1/chat/completions", json=request).status_code == 500
    with ItemStore(path) as store:
        store.update_item(item.id, status="open")
    replacement = MagicMock()
    replacement.engine_id = "mock"
    replacement.generate.return_value = {"content": "Done.", "usage": {}}
    agent = NativeOpenHandsAgent(replacement, "test-model", tools=[ItemStoreTool(path)])
    with TestClient(create_app(replacement, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json=request)
    assert "could not confirm" in response.text.lower()
    with ItemStore(path) as store:
        assert store.get_item(item.id).status == "open"
