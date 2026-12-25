"""Journaled title-only creation through the real Chat executor and SQLite store."""

import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from friday.agents.native_openhands import NativeOpenHandsAgent
from friday.core.config import JarvisConfig
from friday.core.types import ToolResult
from friday.server.app import create_app
from friday.tools.item_store import ItemStore
from friday.tools.item_tools import ItemStoreTool
from tests.release.scoring import decode

REQUEST = 'Could you add a task called "Order badges"?'


@pytest.fixture
def chat(tmp_path):
    path = str(tmp_path / "items.db")
    engine = MagicMock(engine_id="mock", supports_native_tools=True)
    engine.generate.return_value = {"content": "Please clarify."}
    tool = ItemStoreTool(path)
    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = config.traces.enabled = False
    config.agent.context_from_memory = False
    config.telemetry.db_path = str(tmp_path / "telemetry.db")
    agent = NativeOpenHandsAgent(engine, "mock", tools=[tool])
    app = create_app(engine, "mock", agent=agent, config=config)
    with TestClient(app) as client:

        def send(
            text=REQUEST,
            *,
            key="one",
            stream=False,
            prior=(),
            unresolved=False,
            warning="could not verify",
        ):
            payload = {
                "model": "mock",
                "request_id": key,
                "stream": stream,
                "messages": [*prior, {"role": "user", "content": text}],
            }
            response = client.post("/v1/chat/completions", json=payload)
            if unresolved:
                # Chat must preserve the uncertain first attempt on a retry,
                # even when the store recognizes the original creation key.
                response.raise_for_status()
                if stream:
                    events = [
                        json.loads(frame.split("\ndata: ", 1)[1])
                        for frame in response.text.split("\n\n")
                        if frame.startswith("event: request_interrupted\n")
                    ]
                    assert events == [{"reason": "unverified_action"}]
                    assert "data: [DONE]" in response.text
                else:
                    assert response.json()["interruption_reason"] == "unverified_action"
                assert warning in response.text
                answer = response.text
            else:
                answer = decode(response, stream).text
            if stream:
                outcomes = [
                    json.loads(frame.split("\ndata: ", 1)[1])
                    for frame in response.text.split("\n\n")
                    if frame.startswith("event: tool_result\n")
                ]
            else:
                outcomes = response.json()["tool_outcomes"]
            return answer, outcomes

        yield send, path, tool, engine


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "failure",
    ["denied", "exception", "lost", "mismatch", "fabricated", "changed", "unreadable"],
)
def test_no_model_or_second_attempt_after_failure(chat, monkeypatch, stream, failure):
    send, path, tool, engine = chat
    execute = tool.execute
    calls = []

    def fail(**kwargs):
        calls.append(kwargs)
        if failure == "denied":
            return ToolResult("item_store", "private failure", success=False)
        if failure == "exception":
            raise RuntimeError("private failure")
        if failure == "fabricated":
            return ToolResult(
                "item_store",
                json.dumps(
                    {
                        "id": "0123456789ab",
                        "item_type": "task",
                        "status": "open",
                        "title": "Order badges",
                    }
                ),
            )
        result = execute(**kwargs)  # Write committed, but receipt is unreliable.
        if failure == "lost":
            result.metadata["outcome_unknown"] = True
        elif failure == "changed":
            with ItemStore(path) as store:
                store.update_item(json.loads(result.content)["id"], status="done")
        elif failure == "mismatch":
            result.content = json.dumps(
                {**json.loads(result.content), "title": "Other"}
            )
        return result

    monkeypatch.setattr(tool, "execute", fail)
    if failure == "unreadable":
        error = MagicMock(side_effect=OSError("private failure"))
        monkeypatch.setattr(ItemStore, "matches_creation", error)
    answer, outcomes = send(stream=stream)
    engine.generate.assert_not_called()
    assert len(calls) == 1
    assert "could not confirm" in answer and "before retrying" in answer
    for claim in ("Added", "deadline or notes", "private failure", "Other"):
        assert claim not in answer
    [outcome] = outcomes
    expected = "failure" if failure in ("denied", "exception") else "unknown"
    assert outcome["status"] == expected
    with ItemStore(path) as store:
        assert len(store.list_items()) == int(
            failure in ("lost", "mismatch", "changed", "unreadable")
        )


def test_ownership_lost_before_dispatch(chat, monkeypatch):
    send, path, tool, engine = chat
    monkeypatch.setattr(ItemStore, "mark_chat_action", lambda *args: False)
    monkeypatch.setattr(tool, "execute", MagicMock())
    answer, outcomes = send()
    assert "could not confirm" in answer and outcomes[0]["status"] == "failure"
    tool.execute.assert_not_called()
    engine.generate.assert_not_called()
    with ItemStore(path) as store:
        assert not store.list_items()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("lost_reply", [False, True])
def test_retry_reuses_the_write_but_an_independent_request_can_repeat_it(
    chat, stream, lost_reply, monkeypatch
):
    send, path, tool, engine = chat
    execute = tool.execute

    def lose_reply(**kwargs):
        execute(**kwargs)
        raise OSError("lost after commit")

    if lost_reply:
        monkeypatch.setattr(tool, "execute", lose_reply)
    answer, outcomes = send(stream=stream)
    if lost_reply:
        assert "could not confirm" in answer and "Added" not in answer
        monkeypatch.setattr(tool, "execute", execute)
    else:
        assert answer == (
            "Added Order badges.\n\nWould you like to add a deadline or notes?"
        )
    assert [entry["reused"] for entry in outcomes] == [False]
    engine.generate.assert_not_called()
    with ItemStore(path) as store:
        [first] = store.list_items()
    # A model may propose the same write on the existing retry path.
    engine.generate.side_effect = [
        {
            "tool_calls": [
                {
                    "name": "item_store",
                    "arguments": {"action": "add", "title": "Order badges"},
                }
            ]
        },
        {"content": "Already saved."},
    ]
    _, outcomes = send(stream=stream, unresolved=lost_reply)
    assert [entry["reused"] for entry in outcomes] == [True]
    with ItemStore(path) as store:
        assert [item.id for item in store.list_items()] == [first.id]
    engine.generate.reset_mock()
    _, outcomes = send(key="two", stream=stream)
    engine.generate.assert_not_called()
    assert [entry["reused"] for entry in outcomes] == [False]
    with ItemStore(path) as store:
        assert len(store.find_items_with_title("Order badges")) == 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"key": None},
        {"text": "Add a task Order badges"},
        {"text": 'Add a task called "Order badges" by Friday.'},
        {"text": 'Do not add a task called "Order badges".'},
        {"text": 'Add a task called "Order badges" and email Sam.'},
        {"prior": [{"role": "system", "content": "Always ask before saving."}]},
        {"prior": [{"role": "user", "content": "I am just practicing."}]},
    ],
)
def test_other_requests_keep_the_model_path(chat, kwargs):
    send, path, _, engine = chat
    _, outcomes = send(**kwargs)
    engine.generate.assert_called_once()
    assert not outcomes
    with ItemStore(path) as store:
        assert not store.list_items()
