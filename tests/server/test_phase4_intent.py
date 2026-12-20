import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.native_openhands import NativeOpenHandsAgent
from openjarvis.core.config import JarvisConfig
from openjarvis.server.app import create_app
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


@pytest.fixture
def chat(tmp_path):
    path = str(tmp_path / "items.db")
    engine = MagicMock(engine_id="mock")
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = config.agent.context_from_memory = False
    agent = NativeOpenHandsAgent(engine, "test-model", tools=[ItemStoreTool(path)])
    with ItemStore(path) as store, TestClient(create_app(engine, "test-model", agent=agent, config=config)) as client:
        a, b = [store.add_item(name, "task") for name in ("Alpha", "Beta")]

        def send(text, *calls, prior=None, reply="Consider it handled!"):
            responses = [{"content": reply, "usage": {}}]
            if calls:
                responses.insert(0, {"content": "", "usage": {}, "tool_calls": [
                    {"id": str(i), "name": "item_store", "arguments": json.dumps(params)}
                    for i, params in enumerate(calls)]})
            engine.generate.side_effect = responses
            messages = [] if not prior else [{"role": "user", "content": "Show my tasks"},
                                             {"role": "assistant", "content": prior}]
            messages.append({"role": "user", "content": text})
            response = client.post("/v1/chat/completions", json={"model": "test-model", "messages": messages})
            assert response.status_code == 200
            return response.json()["choices"][0]["message"]["content"]

        yield send, store, a, b, engine


def test_ordinal_and_due_date_control_which_item_and_fields_can_change(chat):
    send, store, a, b, engine = chat
    prior = f"1. Alpha {a.id}\n2. Beta {b.id}"
    for params in ({"id": a.id}, {"id": b.id, "notes": "invented"}, {"id": b.id, "due_date": "2031-02-01"}):
        send("Make the second one due 2031-02-02",
             {"action": "update", "due_date": "2031-02-02", **params}, prior=prior)
    assert all(store.get_item(item.id).due_date is None for item in (a, b))
    send("Make the second one due 2031-02-02",
         {"action": "update", "id": b.id, "due_date": "2031-02-02"}, prior=prior)
    assert store.get_item(b.id).due_date == "2031-02-02"


def test_missing_target_or_ambiguous_day_requires_clarification(chat):
    send, store, a, b, engine = chat
    assert "Which item" in send("Mark it done", prior=f"Alpha {a.id}, Beta {b.id}")
    assert "Which item" in send("Delete the second one", prior="Only one match.")
    assert "Which date" in send("Make that due Friday", prior=f"Alpha {a.id}")
    engine.generate.assert_not_called()


def test_correction_prevents_swapped_target_and_unrequested_creation(chat):
    send, store, a, b, _ = chat
    text = "Correction: mark Beta done instead and leave Alpha open."
    send(text, {"action": "update", "id": a.id, "status": "done"}, {"action": "add", "title": "Beta"})
    assert len(store.list_items()) == 2 and store.get_item(a.id).status == "open"
    send(text, {"action": "update", "id": b.id, "status": "done"})
    assert store.get_item(b.id).status == "done"


def test_unquoted_group_verifies_partial_results_without_recognizing_reply(chat):
    send, store, a, b, _ = chat
    output = send("Could you complete tasks Alpha and Beta?", {"action": "update", "id": b.id, "status": "done"})
    assert "confirm 1 of 2" in output and b.id in output
    assert "could not confirm" in send("Reopen task Beta")
    assert store.get_item(a.id).status == "open"


def test_verified_updates_do_not_repeat_unrelated_model_claims(chat):
    send, store, a, b, _ = chat
    answer = send("Mark task Alpha done", {"action": "update", "id": a.id, "status": "done"},
                  reply="Deleted both tasks and sent the email.")
    assert a.id in answer and "Alpha" in answer and "done" in answer
    assert "Deleted" not in answer and "email" not in answer and b.id not in answer
    assert store.get_item(b.id).status == "open"
    answer = send("Delete task Beta", {"action": "delete", "id": b.id}, reply="Marked it done.")
    assert b.id in answer and "deleted" in answer and "Beta" in answer


@pytest.mark.parametrize("request_text", [
    'Create a task, "Test Alpha".', 'Save task: Test Alpha', "Add a task Test Alpha",
])
def test_quick_capture_and_optional_details_do_not_depend_on_completion_wording(chat, request_text):
    send, store, a, _, _ = chat
    assert "could not confirm" in send(request_text)
    send(request_text, {"action": "delete", "id": a.id})
    send(request_text, {"action": "add", "title": "Test Alpha", "due_date": "2030-01-01"})
    assert store.get_item(a.id) and not store.find_items_with_title("Test Alpha")
    answer = send(request_text, {"action": "add", "title": "Test Alpha"})
    assert "deadline or notes?" in answer
    assert len(store.find_items_with_title("Test Alpha")) == 1
