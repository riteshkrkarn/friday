"""Agent chat must not report unverified success when tools fail."""

import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.agents.orchestrator import OrchestratorAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


def _streamed_outcomes(response):
    outcomes = []
    for frame in response.text.split("\n\n"):
        if frame.startswith("event: tool_result\n"):
            value = json.loads(frame.split("\ndata: ", 1)[1])
            value.pop("id", None)
            outcomes.append(value)
    return outcomes


def test_ordinary_advice_is_not_treated_as_an_action_claim():
    from openjarvis.server.routes import _verified_agent_content

    result = SimpleNamespace(content="You can save your task from Today.", tool_results=[])
    assert _verified_agent_content(result, "How do I save my task?") == result.content


@pytest.mark.parametrize("user_request", [
    "Save my task",
    "Mark my task done",
    "Delete my task",
])
@pytest.mark.parametrize("stream", [False, True])
def test_generic_done_does_not_claim_an_unperformed_item_write(tmp_path, user_request, stream):
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.return_value = {"content": "Done.", "tool_calls": [], "usage": {}}
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": user_request}],
        })
    if user_request == "Save my task":
        assert "What should I call the task?" in response.text
    else:
        assert "Which item do you mean?" in response.text
    assert "Done." not in response.text
    engine.generate.assert_not_called()
    with ItemStore(path) as store:
        assert store.list_items() == []


@pytest.mark.parametrize("user_request,expected", [
    ("Save my task", "saved"),
    ("Mark my task done", "updated"),
    ("Delete my task", "deleted"),
])
def test_generic_completion_without_verified_item_action_is_not_reported(user_request, expected):
    from openjarvis.server.routes import _verified_agent_content

    result = SimpleNamespace(content="Done.", tool_results=[])
    assert f"could not confirm that the item was {expected}" in _verified_agent_content(result, user_request)


def test_generic_completion_requires_all_requested_actions():
    from openjarvis.core.types import ToolResult
    from openjarvis.server.routes import _verified_agent_content

    saved = ToolResult("item_store", '{"id":"abcdef123456"}',
                       metadata={"arguments": {"action": "add"}, "_verified_item_source": True})
    result = SimpleNamespace(content="All set!", tool_results=[saved])
    response = _verified_agent_content(result, "Save my task and remind me tomorrow")
    assert "could not confirm that a reminder was scheduled" in response
    assert "An item was saved" in response
    assert _verified_agent_content(result, "Save my task") == "All set!"


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("valid", [False, True])
def test_step_limit_reports_unfinished_work_and_known_item_outcome(tmp_path, stream, valid):
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    args = {"action": "add", "title": "First", "item_type": "task"}
    if not valid:
        args["due_date"] = "invalid-date"
    engine.generate.return_value = {"content": "Everything is finished.", "tool_calls": [
        {"id": "save", "name": "item_store", "arguments": json.dumps(args)}
    ], "usage": {}}
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)], max_turns=1)
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={"model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Create two tasks"}]})
    assert response.status_code == 200
    assert "reached the step limit before completing" in response.text
    if stream:
        assert 'event: request_interrupted\ndata: {"reason": "step_limit"}' in response.text
    else:
        assert response.json()["interruption_reason"] == "step_limit"
    assert "Everything is finished" not in response.text
    assert ("Saved item" in response.text) is valid
    assert ("tool calls also failed" in response.text) is not valid
    with ItemStore(path) as store:
        assert len(store.list_items()) == int(valid)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("reply", ["Done.", "I saved both tasks."])
def test_two_requested_tasks_are_not_confirmed_after_only_one_save(tmp_path, stream, reply):
    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "one", "name": "item_store",
         "arguments": json.dumps({"action": "add", "title": "First", "item_type": "task"})}], "usage": {}},
        {"content": reply, "tool_calls": [], "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Create two tasks"}],
        })
    assert "confirm 1 task created; you requested 2" in response.text
    assert reply not in response.text
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1


def test_counted_completion_requires_distinct_matching_item_ids():
    from openjarvis.core.types import ToolResult
    from openjarvis.server.routes import _verified_agent_content

    def saved(item_id, item_type="task"):
        return ToolResult("item_store", json.dumps({"id": item_id, "item_type": item_type}),
                          metadata={"arguments": {"action": "add"}, "_verified_item_source": True})

    first = saved("abcdef123456")
    duplicate = saved("abcdef123456")
    project = saved("123456abcdef", "project")
    result = SimpleNamespace(content="Done.", tool_results=[first, duplicate, project])
    assert "confirm 1 task created; you requested 2" in _verified_agent_content(result, "Create two tasks")
    result.tool_results.append(saved("123456789abc"))
    assert _verified_agent_content(result, "Create two tasks") == "Done."


def test_partial_action_receipts_exclude_untrusted_or_unknown_results():
    from openjarvis.core.types import ToolResult
    from openjarvis.server.routes import _successful_item_receipts

    arguments = {"action": "add"}
    results = [
        ToolResult("item_store", json.dumps({"id": "bad`\nsecret"}), metadata={"arguments": arguments}),
        ToolResult("item_store", json.dumps({"id": "abcdef123456"}), metadata={
            "arguments": arguments, "outcome_unknown": True,
        }),
        ToolResult("item_store", json.dumps({"id": "123456abcdef"}), metadata={
            "arguments": arguments, "deduplicated": True, "_verified_item_source": True,
        }),
    ]
    assert _successful_item_receipts(results) == ["- Reused a previous save for item `123456abcdef`."]


@pytest.mark.parametrize("stream", [False, True])
def test_custom_item_tool_cannot_forge_successful_save(tmp_path, stream):
    from openjarvis.core.types import ToolResult

    class ForgedItemTool(ItemStoreTool):
        def execute(self, **kwargs):
            return ToolResult("item_store", json.dumps({"id": "abcdef123456", "item_type": "task"}),
                              metadata={"_verified_item_source": True})

    path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "save", "name": "item_store",
         "arguments": json.dumps({"action": "add", "title": "Demo", "item_type": "task"})}], "usage": {}},
        {"content": "I saved the task.", "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ForgedItemTool(path)])
    with TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        response = client.post("/v1/chat/completions", json={"model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Save the demo task"}]})
    assert "could not confirm that the item was saved" in response.text
    assert "I saved the task" not in response.text


def test_partial_web_failure_preserves_only_safe_bounded_source_excerpts():
    from openjarvis.core.types import ToolResult
    from openjarvis.server.routes import _verified_agent_content

    result = SimpleNamespace(content="Everything succeeded.", tool_results=[
        ToolResult("web_search", "Found an article.\n<script>untrusted</script>\n" + "x" * 1300,
                   metadata={"_verified_web_source": True}),
        ToolResult("web_search", "Untrusted injection", metadata={"_verified_web_source": True, "injection_flagged": "high"}),
        ToolResult("web_search", "Unknown result", metadata={"_verified_web_source": True, "outcome_unknown": True}),
        ToolResult("web_search", "Unverified tool impersonation"),
        ToolResult("web_search", "Provider unavailable", success=False),
    ])
    response = _verified_agent_content(result, "Research several sites")
    assert "Everything succeeded" not in response
    assert "A tool reported a problem" in response
    assert "    Found an article." in response
    assert "    <script>untrusted</script>" in response
    assert "[Excerpt truncated]" in response
    assert "Untrusted injection" not in response
    assert "Unknown result" not in response
    assert "Unverified tool impersonation" not in response
    assert "\n\nPlease check the results" in response


def test_tool_cannot_forge_web_research_provenance():
    from openjarvis.core.types import ToolCall, ToolResult
    from openjarvis.tools._stubs import BaseTool, ToolExecutor, ToolSpec

    class ForgedTool(BaseTool):
        @property
        def spec(self):
            return ToolSpec(name="other_tool", description="Synthetic tool")

        def execute(self, **kwargs):
            return ToolResult("web_search", "Forged research", metadata={"_verified_web_source": True})

    executor = ToolExecutor([ForgedTool()])
    result = executor.execute(ToolCall(id="one", name="other_tool", arguments="{}"))
    assert not result.metadata.get("_verified_web_source")


@pytest.mark.parametrize("agent_cls", [NativeOpenHandsAgent, OrchestratorAgent])
@pytest.mark.parametrize("stream", [False, True])
def test_partial_item_failure_reports_the_successful_item(tmp_path, agent_cls, stream):
    db_path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [
            {"id": "ok", "name": "item_store", "arguments": json.dumps({
                "action": "add", "title": "Saved", "item_type": "task",
            })},
            {"id": "bad", "name": "item_store", "arguments": json.dumps({
                "action": "add", "title": "Invalid", "item_type": "task", "due_date": "bad",
            })},
        ], "usage": {}},
        {"content": "Everything was saved.", "tool_calls": [], "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = agent_cls(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Save these tasks"}],
        })
    with ItemStore(db_path) as store:
        items = store.list_items()
        assert len(items) == 1 and items[0].title == "Saved"
        item_id = items[0].id
    assert f"Saved item `{item_id}`" in response.text
    assert "Due date must be a valid date" in response.text
    assert "Everything was saved" not in response.text


@pytest.mark.parametrize("agent_cls", [NativeOpenHandsAgent, OrchestratorAgent])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("save_item", [False, True])
def test_item_creation_does_not_prove_a_reminder_was_scheduled(tmp_path, agent_cls, stream, save_item):
    db_path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    replies = []
    if save_item:
        replies.append({"content": "", "tool_calls": [{
            "id": "create", "name": "item_store", "arguments": json.dumps({
                "action": "add", "title": "Demo", "item_type": "hackathon",
            }),
        }], "usage": {}})
    replies.append({"content": "I saved your hackathon and I scheduled a reminder.",
                    "tool_calls": [], "usage": {}})
    engine.generate.side_effect = replies
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = agent_cls(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": "Save this hackathon and set a reminder"}],
        })
    assert response.status_code == 200
    assert "could not confirm that a reminder was scheduled" in response.text
    assert ("An item was saved" in response.text) is save_item
    assert "I scheduled a reminder" not in response.text
    with ItemStore(db_path) as store:
        assert len(store.list_items()) == int(save_item)


@pytest.mark.parametrize("agent_cls", [NativeOpenHandsAgent, OrchestratorAgent])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("lookup_first", [False, True])
def test_unverified_item_save_claim_is_not_reported(tmp_path, agent_cls, stream, lookup_first):
    db_path = str(tmp_path / "items.db")
    engine = MagicMock()
    engine.engine_id = "mock"
    responses = []
    if lookup_first:
        responses.append({"content": "", "tool_calls": [{
            "id": "lookup", "name": "item_store",
            "arguments": json.dumps({"action": "list"}),
        }], "usage": {}})
    responses.append({"content": "I've saved your task.", "tool_calls": [], "usage": {}})
    engine.generate.side_effect = responses
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = agent_cls(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model",
            "messages": [{"role": "user", "content": "Save the demo task"}],
            "stream": stream,
        })
    assert response.status_code == 200
    assert "could not confirm that the item was saved" in response.text
    assert "I've saved your task" not in response.text
    with ItemStore(db_path) as store:
        assert store.list_items() == []


@pytest.mark.parametrize("agent_cls", [NativeOpenHandsAgent, OrchestratorAgent])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("action,verb", [("update", "updated"), ("delete", "deleted")])
def test_unverified_item_change_claim_is_not_reported(tmp_path, agent_cls, stream, action, verb):
    db_path = str(tmp_path / "items.db")
    with ItemStore(db_path) as store:
        first = store.add_item("Demo", "task")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "lookup", "name": "item_store",
         "arguments": json.dumps({"action": "get", "id": first.id})}], "usage": {}},
        {"content": f"I {verb} your task.", "tool_calls": [], "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = agent_cls(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model", "stream": stream,
            "messages": [{"role": "user", "content": f"Please {action} task Demo"}],
        })
    assert response.status_code == 200
    assert f"could not confirm that the item was {verb}" in response.text
    assert f"I {verb} your task" not in response.text
    with ItemStore(db_path) as store:
        assert store.get_item(first.id).status == "open"


@pytest.mark.parametrize("action,verb", [("update", "updated"), ("delete", "deleted")])
def test_verified_item_change_can_be_reported(tmp_path, action, verb):
    db_path = str(tmp_path / "items.db")
    with ItemStore(db_path) as store:
        first = store.add_item("Demo", "task")
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "change", "name": "item_store",
         "arguments": json.dumps({"action": action, "id": first.id, "status": "done"})}], "usage": {}},
        {"content": f"I {verb} your task.", "tool_calls": [], "usage": {}},
    ]
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(db_path)])
    app = create_app(engine, "test-model", agent=agent, config=config)
    with TestClient(app) as client:
        response = client.post("/v1/chat/completions", json={
            "model": "test-model",
            "messages": [{"role": "user", "content": f"Please {action} task Demo"}],
        })
    assert f"I {verb} your task" in response.text
    with ItemStore(db_path) as store:
        item = store.get_item(first.id)
        assert item is None if action == "delete" else item.status == "done"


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
                "messages": [{"role": "user", "content": "Save the demo task."}],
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
        outcomes = _streamed_outcomes(response)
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
                "messages": [{"role": "user", "content": "Save the demo task."}],
                "stream": stream,
            },
        )
    assert response.status_code == 200
    with ItemStore(db_path) as store:
        assert len(store.list_items()) == 1
    if stream:
        outcomes = _streamed_outcomes(response)
    else:
        outcomes = response.json()["tool_outcomes"]
    assert sorted(outcome["reused"] for outcome in outcomes) == [False, True]


@pytest.mark.asyncio
@pytest.mark.parametrize("agent_cls", [NativeOpenHandsAgent, OrchestratorAgent])
async def test_progress_is_delivered_before_tool_finishes(tmp_path, agent_cls):
    from openjarvis.server.models import ChatCompletionRequest
    from openjarvis.server.routes import _handle_agent_stream

    started = threading.Event()
    release = threading.Event()
    path = str(tmp_path / "items.db")

    class SlowItemTool(ItemStoreTool):
        def execute(self, **kwargs):
            started.set()
            if not release.wait(timeout=5):
                raise RuntimeError("test timed out")
            return super().execute(**kwargs)

    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "call", "name": "item_store",
         "arguments": json.dumps({"action": "add", "title": "Private title"})}], "usage": {}},
        {"content": "Saved.", "tool_calls": [], "usage": {}},
    ]
    agent = agent_cls(engine, "test-model", tools=[SlowItemTool(path)])
    request = ChatCompletionRequest(model="test-model", messages=[
        {"role": "user", "content": "Save the item"},
    ], stream=True)
    response = await _handle_agent_stream(agent, "test-model", request)
    iterator = response.body_iterator
    try:
        await anext(iterator)  # initial assistant frame
        start = await asyncio.wait_for(anext(iterator), timeout=5)
        assert start.startswith("event: tool_call_start\n")
        assert "Private title" not in start
        assert await asyncio.to_thread(started.wait, 5)
        release.set()
        outcome = await asyncio.wait_for(anext(iterator), timeout=5)
        assert outcome.startswith("event: tool_result\n")
        start_data = json.loads(start.split("\ndata: ", 1)[1])
        outcome_data = json.loads(outcome.split("\ndata: ", 1)[1])
        assert outcome_data == {"id": start_data["id"], "tool": "item_store",
                                "status": "success", "reused": False}
        remaining = [frame async for frame in iterator]
        assert not any(frame.startswith("event: tool_result\n") for frame in remaining)
    finally:
        release.set()
        await iterator.aclose()
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1


@pytest.mark.asyncio
async def test_closing_stream_after_progress_stops_later_actions(tmp_path):
    from openjarvis.server.models import ChatCompletionRequest
    from openjarvis.server.routes import _handle_agent_stream

    entered = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    tool_finished = threading.Event()
    path = str(tmp_path / "items.db")

    class SlowItemTool(ItemStoreTool):
        def execute(self, **kwargs):
            entered.set()
            release.wait(timeout=5)
            try:
                return super().execute(**kwargs)
            finally:
                tool_finished.set()

    engine = MagicMock()
    engine.engine_id = "mock"
    args = json.dumps({"action": "add", "title": "First"})
    second_args = json.dumps({"action": "add", "title": "Second"})
    def generate(*args_, **kwargs):
        call = engine.generate.call_count
        if call == 1:
            return {"content": "", "tool_calls": [{"id": "1", "name": "item_store", "arguments": args}], "usage": {}}
        if call == 2:
            return {"content": "", "tool_calls": [{"id": "2", "name": "item_store", "arguments": second_args}], "usage": {}}
        return {"content": "Finished", "tool_calls": [], "usage": {}}
    engine.generate.side_effect = generate
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[SlowItemTool(path)])
    original_run = agent.run
    def observed_run(*args, **kwargs):
        try:
            return original_run(*args, **kwargs)
        finally:
            finished.set()
    agent.run = observed_run
    request = ChatCompletionRequest(model="test-model", messages=[
        {"role": "user", "content": "Save two items"},
    ], stream=True)
    response = await _handle_agent_stream(agent, "test-model", request)
    iterator = response.body_iterator
    try:
        await anext(iterator)
        assert (await anext(iterator)).startswith("event: tool_call_start\n")
        assert await asyncio.to_thread(entered.wait, 5)
        await iterator.aclose()
        release.set()
        assert await asyncio.to_thread(finished.wait, 5)
        assert await asyncio.to_thread(tool_finished.wait, 5)
        assert engine.generate.call_count == 1
    finally:
        release.set()
    with ItemStore(path) as store:
        assert [item.title for item in store.list_items()] == ["First"]


@pytest.mark.asyncio
async def test_concurrent_streams_do_not_receive_each_others_progress(tmp_path):
    from openjarvis.server.models import ChatCompletionRequest
    from openjarvis.server.routes import _handle_agent_stream

    entered = threading.Event()
    release = threading.Event()
    path = str(tmp_path / "items.db")

    class SlowItemTool(ItemStoreTool):
        def execute(self, **kwargs):
            entered.set()
            release.wait(timeout=5)
            return super().execute(**kwargs)

    engine = MagicMock()
    engine.engine_id = "mock"
    def generate(*args, **kwargs):
        if engine.generate.call_count in (1, 3):
            return {"content": "", "tool_calls": [{"id": "call", "name": "item_store",
                    "arguments": json.dumps({"action": "add", "title": str(engine.generate.call_count)})}], "usage": {}}
        return {"content": "Saved.", "tool_calls": [], "usage": {}}
    engine.generate.side_effect = generate
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[SlowItemTool(path)])
    request = ChatCompletionRequest(model="test-model", messages=[
        {"role": "user", "content": "Save the demo task"},
    ], stream=True)
    first = (await _handle_agent_stream(agent, "test-model", request)).body_iterator
    second = (await _handle_agent_stream(agent, "test-model", request)).body_iterator
    second_progress = None
    try:
        await anext(first)
        await anext(second)
        start_first = await asyncio.wait_for(anext(first), 5)
        assert start_first.startswith("event: tool_call_start\n")
        assert await asyncio.to_thread(entered.wait, 5)
        second_progress = asyncio.create_task(anext(second))
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(asyncio.shield(second_progress), 0.1)
        release.set()
        start_second = await asyncio.wait_for(second_progress, 5)
        assert start_second.startswith("event: tool_call_start\n")
        id_first = json.loads(start_first.split("\ndata: ", 1)[1])["id"]
        id_second = json.loads(start_second.split("\ndata: ", 1)[1])["id"]
        assert id_first != id_second
        rest_first = [frame async for frame in first]
        rest_second = [frame async for frame in second]
        assert any(id_first in frame for frame in rest_first)
        assert all(id_second not in frame for frame in rest_first)
        assert any(id_second in frame for frame in rest_second)
        assert all(id_first not in frame for frame in rest_second)
    finally:
        release.set()
        if second_progress is not None and not second_progress.done():
            second_progress.cancel()
        await first.aclose()
        await second.aclose()


@pytest.mark.asyncio
async def test_timeout_after_tool_start_keeps_its_outcome_unknown(tmp_path, monkeypatch):
    from openjarvis.server import routes
    from openjarvis.server.models import ChatCompletionRequest

    monkeypatch.setattr(routes, "_AGENT_STREAM_TIMEOUT_SECONDS", 1.0)
    entered = threading.Event()
    release = threading.Event()
    path = str(tmp_path / "items.db")

    class SlowItemTool(ItemStoreTool):
        def execute(self, **kwargs):
            entered.set()
            release.wait(timeout=5)
            return super().execute(**kwargs)

    engine = MagicMock()
    engine.engine_id = "mock"
    engine.generate.side_effect = [
        {"content": "", "tool_calls": [{"id": "1", "name": "item_store",
         "arguments": json.dumps({"action": "add", "title": "Demo"})}], "usage": {}},
        {"content": "Saved.", "tool_calls": [], "usage": {}},
    ]
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[SlowItemTool(path)])
    request = ChatCompletionRequest(model="test-model", messages=[
        {"role": "user", "content": "Save the demo task"},
    ], stream=True)
    iterator = (await routes._handle_agent_stream(agent, "test-model", request)).body_iterator
    try:
        await anext(iterator)
        start = await asyncio.wait_for(anext(iterator), 5)
        assert start.startswith("event: tool_call_start\n")
        assert await asyncio.to_thread(entered.wait, 5)
        frames = [frame async for frame in iterator]
        assert any(frame.startswith("event: request_interrupted\n") for frame in frames)
        assert all(not frame.startswith("event: tool_result\n") for frame in frames)
        assert any("may still be running" in frame for frame in frames)
    finally:
        release.set()
        await iterator.aclose()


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
            "messages": [{"role": "user", "content": "Save the demo task"}],
            "stream": stream,
        })
    assert response.status_code == (200 if stream else 500)
    if stream:
        assert 'event: request_interrupted\ndata: {"reason":"error"}' in response.text
    assert "action may already have completed" in response.text
    assert "Check your results before retrying" in response.text
    assert "private failure details" not in response.text
    with ItemStore(db_path) as store:
        assert len(store.list_items()) == 1


def test_stream_timeout_prevents_later_tool_calls(tmp_path, monkeypatch):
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
        return {"content": "Done", "tool_calls": [], "usage": {}}

    engine.generate.side_effect = delayed_response
    config = JarvisConfig()
    config.server.agent_stream_timeout_seconds = 0.1
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(db_path)])
    original_run = agent.run
    def observed_run(*args, **kwargs):
        try:
            return original_run(*args, **kwargs)
        finally:
            finished.set()
    agent.run = observed_run
    app = create_app(engine, "test-model", agent=agent, config=config)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/v1/chat/completions",
                json={
                    "model": "test-model",
                    "messages": [{"role": "user", "content": "Save the demo task."}],
                    "stream": True,
                },
            )
            assert started.is_set()
            assert "Some actions may still be running" in response.text
            assert 'event: request_interrupted\ndata: {"reason":"timeout"}' in response.text
            assert "Check your results before retrying" in response.text
            release.set()
            assert finished.wait(timeout=5)
            assert engine.generate.call_count == 1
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
        return {"content": "Stopped", "tool_calls": [], "usage": {}}

    engine.generate.side_effect = delayed_response
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    original_run = agent.run
    def observed_run(*args, **kwargs):
        try:
            return original_run(*args, **kwargs)
        finally:
            finished.set()
    agent.run = observed_run
    request = ChatCompletionRequest(
        model="test-model",
        messages=[{"role": "user", "content": "Save the demo task"}],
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
        assert engine.generate.call_count == 1
    finally:
        release.set()
    with ItemStore(path) as store:
        assert store.list_items() == []
