"""Explicitly identified chat retries must reuse the same item creations."""

import hashlib
import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.core.types import ToolCall, ToolResult
from openjarvis.server.app import create_app
from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool
from openjarvis.tools.web_search import WebSearchTool


def send_request(path, agent_cls, request_id, *, stream=False, duplicate=False, title="Demo", user_text="Save the demo task", headers=None, conversation_id=None):
    engine = MagicMock()
    engine.engine_id = "mock"
    calls = [{"id": "one", "name": "item_store", "arguments": json.dumps({
        "action": "add", "title": title, "item_type": "task",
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
        return client.post("/v1/chat/completions", headers=headers, json={
            "model": "test-model", "stream": stream,
            "request_id": request_id,
            "conversation_id": conversation_id,
            "messages": [{"role": "user", "content": user_text}],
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
    user_text = "Create two identical tasks"
    first = send_request(path, NativeOpenHandsAgent, "request-1", duplicate=True, user_text=user_text)
    retry = send_request(path, NativeOpenHandsAgent, "request-1", duplicate=True, user_text=user_text)
    assert first.status_code == retry.status_code == 200
    assert [entry["reused"] for entry in retry.json()["tool_outcomes"]] == [True, True]
    with ItemStore(path) as store:
        assert len(store.list_items()) == 2


def test_time_zone_change_does_not_repeat_a_confirmed_item_creation(tmp_path):
    path = str(tmp_path / "items.db")
    first = send_request(path, NativeOpenHandsAgent, "timezone-retry",
                         headers={"X-OpenJarvis-Timezone": "UTC"})
    retry = send_request(path, NativeOpenHandsAgent, "timezone-retry",
                         headers={"X-OpenJarvis-Timezone": "Asia/Kolkata"})
    assert first.status_code == retry.status_code == 200
    assert retry.json()["tool_outcomes"][0]["reused"] is True
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1


def test_same_request_id_is_isolated_between_conversations(tmp_path):
    path = str(tmp_path / "items.db")
    first = send_request(path, NativeOpenHandsAgent, "shared-id", conversation_id="chat-a")
    retry = send_request(path, NativeOpenHandsAgent, "shared-id", conversation_id="chat-a")
    other = send_request(path, NativeOpenHandsAgent, "shared-id", conversation_id="chat-b")
    assert first.status_code == retry.status_code == other.status_code == 200
    assert retry.json()["tool_outcomes"][0]["reused"] is True
    assert other.json()["tool_outcomes"][0]["reused"] is False
    with ItemStore(path) as store:
        assert len(store.list_items()) == 2


def test_agent_cannot_request_duplicate_on_users_behalf(tmp_path):
    path = str(tmp_path / "items.db")
    response = send_request(path, NativeOpenHandsAgent, "request-1", duplicate=True)
    assert response.status_code == 200
    assert [entry["reused"] for entry in response.json()["tool_outcomes"]] == [False, True]
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1


def test_retry_does_not_add_an_extra_item_not_in_the_original_attempt(tmp_path):
    path = str(tmp_path / "items.db")
    user_text = "Create two identical tasks"
    first = send_request(path, NativeOpenHandsAgent, "request-1", user_text=user_text)
    retry = send_request(path, NativeOpenHandsAgent, "request-1", duplicate=True, user_text=user_text)
    assert first.status_code == retry.status_code == 200
    outcomes = retry.json()["tool_outcomes"]
    assert outcomes[0]["reused"] is True
    assert outcomes[1]["status"] == "failure"
    assert "A new item was not created during the retry" in retry.text
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1


def test_retry_can_create_item_if_first_attempt_fails_before_any_action(tmp_path):
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = RuntimeError("provider unavailable")
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        first = client.post("/v1/chat/completions", json={
            "model": "test-model", "request_id": "request-1",
            "messages": [{"role": "user", "content": "Save the demo task"}],
        })
    assert first.status_code == 500
    retry = send_request(path, NativeOpenHandsAgent, "request-1")
    assert retry.status_code == 200
    assert retry.json()["tool_outcomes"][0]["status"] == "success"
    with ItemStore(path) as store:
        assert [item.title for item in store.list_items()] == ["Demo"]


def test_deleted_item_is_not_recreated_by_retry(tmp_path):
    path = str(tmp_path / "items.db")
    send_request(path, NativeOpenHandsAgent, "request-1")
    with ItemStore(path) as store:
        assert store.delete_item(store.list_items()[0].id)
    retry = send_request(path, NativeOpenHandsAgent, "request-1")
    assert "could not confirm" in retry.text
    with ItemStore(path) as store:
        assert store.list_items() == []


@pytest.mark.parametrize("stream", [False, True])
def test_changed_item_details_conflict_on_retry_instead_of_creating_another(tmp_path, stream):
    path = str(tmp_path / "items.db")
    first = send_request(path, NativeOpenHandsAgent, "request-1", stream=stream)
    retry = send_request(path, NativeOpenHandsAgent, "request-1", stream=stream, title="Other")
    assert first.status_code == retry.status_code == 200
    assert "Item details differ from the earlier attempt" in retry.text
    with ItemStore(path) as store:
        assert [item.title for item in store.list_items()] == ["Demo"]


def test_retry_reuses_a_record_created_with_previous_key_format(tmp_path):
    path = str(tmp_path / "items.db")
    payload = json.dumps({
        "title": "Demo", "item_type": "task", "due_date": None,
        "status": "open", "needs_update": None, "notes": "",
    }, sort_keys=True, ensure_ascii=False)
    old_scope = json.dumps(["request-1", payload, 0], ensure_ascii=False)
    old_key = "chat:" + hashlib.sha256(old_scope.encode("utf-8")).hexdigest()
    with ItemStore(path) as store:
        first = store.add_item("Demo", "task", idempotency_key=old_key)
    retry = send_request(path, NativeOpenHandsAgent, "request-1")
    assert retry.json()["tool_outcomes"][0]["reused"] is True
    with ItemStore(path) as store:
        assert [item.id for item in store.list_items()] == [first.id]


def test_previous_key_format_can_retry_an_item_created_with_new_format(tmp_path):
    path = str(tmp_path / "items.db")
    send_request(path, NativeOpenHandsAgent, "request-1")
    payload = json.dumps({
        "title": "Demo", "item_type": "task", "due_date": None,
        "status": "open", "needs_update": None, "notes": "",
    }, sort_keys=True, ensure_ascii=False)
    old_scope = json.dumps(["request-1", payload, 0], ensure_ascii=False)
    old_key = "chat:" + hashlib.sha256(old_scope.encode("utf-8")).hexdigest()
    with ItemStore(path) as store:
        first = store.list_items()[0]
        retry = store.add_item("Demo", "task", idempotency_key=old_key)
        assert retry.id == first.id
        assert len(store.list_items()) == 1


def test_custom_item_subclass_is_not_assumed_idempotent_on_retry(tmp_path):
    calls = []

    class CustomItemTool(ItemStoreTool):
        def execute(self, **kwargs):
            calls.append(kwargs)
            return ToolResult(tool_name="item_store", content="custom side effect")

    executor = ToolExecutor([CustomItemTool(str(tmp_path / "items.db"))])
    executor._is_retry = True
    result = executor.execute(ToolCall("add", "item_store", json.dumps({"action": "add", "title": "Demo"})))
    assert not result.success and result.metadata["retry_blocked"]
    assert calls == []


def test_custom_web_subclass_is_not_assumed_read_only_on_retry():
    calls = []

    class CustomWebTool(WebSearchTool):
        def execute(self, **kwargs):
            calls.append(kwargs)
            return ToolResult(tool_name="web_search", content="custom side effect")

    # A module/name claim alone must not make a custom implementation trusted.
    CustomWebTool.__module__ = "openjarvis.tools.web_search"
    CustomWebTool.__name__ = "WebSearchTool"
    executor = ToolExecutor([CustomWebTool()])
    executor._is_retry = True
    result = executor.execute(ToolCall("search", "web_search", json.dumps({"query": "example"})))
    assert not result.success and result.metadata["retry_blocked"]
    assert calls == []


@pytest.mark.parametrize("stream", [False, True])
def test_external_action_is_not_repeated_on_retry(tmp_path, stream):
    path = str(tmp_path / "items.db")
    effects = []

    class ExternalTool(BaseTool):
        tool_id = "external_action"

        @property
        def spec(self):
            return ToolSpec(name=self.tool_id, description="Perform an external action")

        def execute(self, **kwargs):
            effects.append("performed")
            return ToolResult(tool_name=self.tool_id, content="Done")

    def post(request_id):
        engine = MagicMock()
        engine.engine_id = "mock"
        engine.generate.side_effect = [
            {"content": "", "tool_calls": [{"id": "a", "name": "external_action",
             "arguments": "{}"}], "usage": {}},
            {"content": "Done.", "tool_calls": [], "usage": {}},
        ]
        config = JarvisConfig()
        config.capture.enabled = False
        config.reminders.enabled = False
        config.agent.context_from_memory = False
        agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path), ExternalTool()])
        app = create_app(engine, "test-model", agent=agent, config=config)
        with TestClient(app) as client:
            return client.post("/v1/chat/completions", json={
                "model": "test-model", "stream": stream, "request_id": request_id,
                "messages": [{"role": "user", "content": "Perform the action"}],
            })

    first = post("request-1")
    retry = post("request-1")
    new_request = post("request-2")
    assert first.status_code == retry.status_code == new_request.status_code == 200
    assert "could not confirm" in retry.text
    assert "Some tools were not run on retry" in retry.text
    assert len(effects) == 2
