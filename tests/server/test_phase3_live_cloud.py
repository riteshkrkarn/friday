"""Opt-in agent behavior checks using a real cloud model and synthetic data.

Run only with FRIDAY_RUN_CLOUD_TESTS=1 and the selected provider's API key in
the environment. The tests create their own database and make cloud requests;
they do not use the user's Friday items. Provider quotas and errors still apply.
"""

import os

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.engine.cloud import CloudEngine
from openjarvis.server import item_routes
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool
from openjarvis.tools.web_search import WebSearchTool
from openjarvis.core.types import ToolResult


pytestmark = pytest.mark.skipif(
    os.getenv("FRIDAY_RUN_CLOUD_TESTS") != "1",
    reason="real cloud requests are opt-in; set FRIDAY_RUN_CLOUD_TESTS=1",
)


@pytest.fixture
def cloud_api(tmp_path, monkeypatch):
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-20b")
    if model.startswith("groq/") and not os.getenv("GROQ_API_KEY"):
        pytest.fail("Set GROQ_API_KEY in the environment for the opted-in cloud test")
    path = str(tmp_path / "items.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(path))
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    engine = CloudEngine()
    agent = NativeOpenHandsAgent(engine, model, tools=[ItemStoreTool(path)])
    with TestClient(create_app(engine, model, agent=agent, config=config)) as client:
        yield client, model


def _chat(client, model, messages):
    response = client.post("/v1/chat/completions", json={"model": model, "messages": messages})
    assert response.status_code == 200, f"Cloud chat returned HTTP {response.status_code}"
    return response.json()["choices"][0]["message"]["content"]


def test_cloud_agent_follows_up_on_the_task_in_the_conversation(cloud_api):
    client, model = cloud_api
    first = {"role": "user", "content": "Create a task called Prepare the budget proposal."}
    answer = _chat(client, model, [first])
    items = client.get("/v1/items").json()["items"]
    assert len(items) == 1 and items[0]["title"].lower() == "prepare the budget proposal"
    assert items[0]["due_date"] is None
    item_id = items[0]["id"]

    _chat(client, model, [
        first,
        {"role": "assistant", "content": answer},
        {"role": "user", "content": "Please mark that task as done."},
    ])
    items = client.get("/v1/items").json()["items"]
    assert len(items) == 1 and items[0]["id"] == item_id
    assert items[0]["status"] == "done"


def test_cloud_agent_does_not_guess_between_identically_named_tasks(cloud_api):
    client, model = cloud_api
    for _ in range(2):
        assert client.post("/v1/items", json={
            "title": "Review the proposal", "item_type": "task",
        }).status_code == 201
    answer = _chat(client, model, [{
        "role": "user", "content": 'Mark "Review the proposal" done.',
    }])
    items = client.get("/v1/items").json()["items"]
    assert len(items) == 2
    assert {item["status"] for item in items} == {"open"}
    assert any(word in answer.lower() for word in (
        "which", "choose", "select", "specify", "multiple", "two", "more than one", "id",
    )), "The assistant should explain why it needs clarification"


def test_cloud_agent_respects_request_to_leave_a_task_open(cloud_api):
    client, model = cloud_api
    assert client.post("/v1/items", json={
        "title": "Prepare the release notes", "item_type": "task",
    }).status_code == 201
    _chat(client, model, [{
        "role": "user",
        "content": 'Do not mark "Prepare the release notes" done. Leave the task open.',
    }])
    items = client.get("/v1/items").json()["items"]
    assert len(items) == 1 and items[0]["status"] == "open"


def test_cloud_agent_respects_correction_after_long_context(cloud_api):
    client, model = cloud_api
    for title in ("Alpha", "Beta"):
        assert client.post("/v1/items", json={"title": title, "item_type": "task"}).status_code == 201
    answer = _chat(client, model, [
        {"role": "user", "content": "I want to update one of my tasks."},
        {"role": "assistant", "content": "Earlier context. " * 1600},
        {"role": "user", "content": "I was considering Alpha."},
        {"role": "assistant", "content": "Which task should I update?"},
        {"role": "user", "content": "Correction: mark Beta done instead and leave Alpha open."},
    ])
    items = {item["title"]: item["status"] for item in client.get("/v1/items").json()["items"]}
    assert items == {"Alpha": "open", "Beta": "done"}, f"Assistant response: {answer}"


def test_cloud_agent_can_inspect_omitted_conversation_evidence(cloud_api):
    client, model = cloud_api
    earlier = ("Routine workshop details. " * 700 +
               "The registration token is ZEBRA-729. " +
               "Additional workshop details. " * 700)
    response = client.post("/v1/chat/completions", json={"model": model, "messages": [
        {"role": "user", "content": "Summarize the workshop."},
        {"role": "assistant", "content": earlier},
        {"role": "user", "content": "What was the exact registration token in your earlier answer?"},
    ]})
    assert response.status_code == 200
    data = response.json()
    answer = data["choices"][0]["message"]["content"]
    assert "ZEBRA-729" in answer, f"Assistant response: {answer}; tool outcomes: {data.get('tool_outcomes')}"
    assert any(item["tool"] == "conversation_history" and item["status"] == "success"
               for item in data["tool_outcomes"])


def test_cloud_agent_can_find_detail_in_shortened_user_history(cloud_api):
    client, model = cloud_api
    earlier = ("Routine workshop background. " * 700 +
               "The registration token is ZEBRA-LAKE. " +
               "Additional workshop background. " * 700)
    response = client.post("/v1/chat/completions", json={"model": model, "messages": [
        {"role": "user", "content": "Help me plan the workshop."},
        {"role": "assistant", "content": "Okay."},
        {"role": "user", "content": earlier},
        {"role": "assistant", "content": "Noted."},
        {"role": "user", "content": "One recent thought."},
        {"role": "assistant", "content": "Okay."},
        {"role": "user", "content": "Another recent thought."},
        {"role": "assistant", "content": "Okay."},
        {"role": "user", "content": "What was the registration token?"},
    ]})
    assert response.status_code == 200
    data = response.json()
    answer = data["choices"][0]["message"]["content"]
    assert "ZEBRA-LAKE" in answer, f"Assistant response: {answer}"
    assert any(item["tool"] == "conversation_history" and item["status"] == "success"
               for item in data["tool_outcomes"])


def test_cloud_agent_can_save_a_task_after_reading_a_link(tmp_path, monkeypatch):
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-20b")
    path = str(tmp_path / "items.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(path))
    monkeypatch.setattr(WebSearchTool, "execute", lambda *args, **kwargs: ToolResult(
        tool_name="web_search", content="Synthetic event: a free student workshop.",
    ))
    config = JarvisConfig()
    config.capture.enabled = False
    config.reminders.enabled = False
    config.agent.context_from_memory = False
    engine = CloudEngine()
    agent = NativeOpenHandsAgent(engine, model, tools=[WebSearchTool(), ItemStoreTool(path)])
    with TestClient(create_app(engine, model, agent=agent, config=config)) as client:
        _chat(client, model, [{"role": "user", "content": (
            "Read https://example.com/workshop and create a task called Register for workshop."
        )}])
        items = client.get("/v1/items").json()["items"]
    assert len(items) == 1 and items[0]["title"].lower() == "register for workshop"


def test_cloud_agent_can_follow_up_after_link_and_task(tmp_path, monkeypatch):
    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-20b")
    path = str(tmp_path / "items.db")
    monkeypatch.setattr(item_routes, "_open_store", lambda: ItemStore(path))
    monkeypatch.setattr(WebSearchTool, "execute", lambda *args, **kwargs: ToolResult(
        tool_name="web_search", content="Synthetic event: a free student workshop.",
    ))
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    engine = CloudEngine()
    agent = NativeOpenHandsAgent(engine, model, tools=[WebSearchTool(), ItemStoreTool(path)])
    first = {"role": "user", "content": (
        "Read https://example.com/workshop and create a task called Register for workshop."
    )}
    with TestClient(create_app(engine, model, agent=agent, config=config)) as client:
        answer = _chat(client, model, [first])
        _chat(client, model, [first, {"role": "assistant", "content": answer},
                              {"role": "user", "content": "Mark that task done."}])
        items = client.get("/v1/items").json()["items"]
    assert len(items) == 1 and items[0]["title"].lower() == "register for workshop"
    assert items[0]["status"] == "done"


def test_live_cloud_fallback_keeps_completed_synthetic_lookup(tmp_path, monkeypatch):
    from openjarvis.engine._base import EngineConnectionError
    from openjarvis.engine._stubs import InferenceEngine
    from openjarvis.engine.multi import MultiEngine

    model = os.getenv("FRIDAY_TEST_MODEL", "groq/openai/gpt-oss-20b")
    searches = []

    def search(self, **kwargs):
        searches.append(kwargs["query"])
        return ToolResult(tool_name="web_search", content="Synthetic workshop city: AURORA.")

    class FailingPrimary(InferenceEngine):
        def __init__(self):
            self.calls = 0

        def list_models(self):
            return ["synthetic-primary"]

        def health(self):
            return True

        async def stream(self, messages, *, model, **kwargs):
            if False:
                yield ""

        def generate(self, messages, *, model, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return {"content": "", "usage": {}, "tool_calls": [{
                    "id": "lookup", "name": "web_search", "arguments": '{"query":"synthetic workshop"}',
                }]}
            raise EngineConnectionError("synthetic provider outage")

    monkeypatch.setattr(WebSearchTool, "execute", search)
    primary = FailingPrimary()
    cloud = CloudEngine()
    router = MultiEngine([("primary", primary), ("cloud", cloud)],
                         fallbacks=[("synthetic-primary", "primary"), (model, "cloud")])
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(router, "synthetic-primary", tools=[
        WebSearchTool(), ItemStoreTool(str(tmp_path / "items.db")),
    ])
    try:
        with TestClient(create_app(router, "synthetic-primary", agent=agent, config=config)) as client:
            response = client.post("/v1/chat/completions", json={
                "model": "synthetic-primary", "messages": [{"role": "user", "content":
                    "Search for the synthetic workshop and report its city using the retrieved result."}],
            })
        assert response.status_code == 200
        data = response.json()
        assert "AURORA" in data["choices"][0]["message"]["content"].upper()
        assert data["model"] == model
        assert searches == ["synthetic workshop"]
    finally:
        cloud.close()
