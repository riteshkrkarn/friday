"""Exercise the local read and model-assisted write against a temporary Today DB."""

import json

import pytest

from friday.core.types import ToolResult
from friday.tools.item_store import ItemStore
from tests.server.test_local_task_creation import chat as chat

REQUEST = "Please mark the task Proofread done."


def update(item_id, **extra):
    args = {"action": "update", "id": item_id, "status": "done", **extra}
    return {"name": "item_store", "arguments": json.dumps(args)}


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("other", ["task", "project", "variant", "overflow"])
def test_ambiguous_title_asks_for_id_without_writing(chat, stream, other):
    send, path, _, engine = chat
    with ItemStore(path) as store:
        first = store.add_item(
            "Proofread", "task", due_date="2031-04-01", notes="private"
        )
        second = store.add_item(
            "proofread" if other == "variant" else "Proofread",
            "project" if other == "project" else "task",
        )
        if other == "overflow":
            for _ in range(25):
                store.add_item("Proofread", "task")
        before = [i.to_dict() for i in store.list_items()]
        text, outcomes = send(REQUEST, stream=stream)
        assert "Which task ID" in text and "private" not in text
        assert "2031-04-01" in text and first.id in text and second.id in text
        if other == "overflow":
            assert "More matches" in text
        assert [i.to_dict() for i in store.list_items()] == before
    engine.generate.assert_not_called()
    assert len(outcomes) == 1


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("case", ["missing", "project", "done", "archived"])
def test_no_update_needed(chat, stream, case):
    send, path, _, engine = chat
    with ItemStore(path) as store:
        store.add_item("Proofread later", "task", notes="Proofread")
        if case == "project":
            store.add_item("Proofread", "project")
        if case in ("done", "archived"):
            store.add_item("Proofread", "task", status=case)
        before = [i.to_dict() for i in store.list_items()]
        text, outcomes = send(REQUEST, stream=stream)
        if case in ("missing", "project"):
            assert "couldn't find a task" in text and "title or ID?" in text
        else:
            assert case in text and "No changes" in text
        assert "Marked" not in text and len(outcomes) == 1
        assert [i.to_dict() for i in store.list_items()] == before
    engine.generate.assert_not_called()


@pytest.mark.parametrize("stream", [False, True])
def test_one_candidate_only_and_model_must_propose_write(chat, stream):
    send, path, _, engine = chat
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task", notes="PRIVATE NOTE")
        for i in range(54):
            store.add_item(
                f"Unrelated {i}", "task", due_date="2031-05-05", notes="Proofread"
            )

        def propose(messages, **kwargs):
            assert store.get_item(task.id).status == "open"
            assert [f["function"]["name"] for f in kwargs["tools"]] == ["item_store"]
            assert "PRIVATE NOTE" not in str(messages) and "Unrelated" not in str(
                messages
            )
            (call,) = messages[-2].tool_calls
            assert call.id == messages[-1].tool_call_id
            assert json.loads(call.arguments) == {
                "action": "list",
                "title": "Proofread",
            }
            (match,) = json.loads(messages[-1].text)
            assert match["id"] == task.id and match["title"] == task.title
            return {"tool_calls": [update(task.id)]}

        engine.generate.side_effect = propose
        text, outcomes = send(REQUEST, stream=stream)
        assert task.id in text and "Proofread" in text and "as done" in text
        assert len(outcomes) == 2 and all(o["status"] == "success" for o in outcomes)
        assert store.get_item(task.id).status == "done"
        assert store.get_item(task.id).notes == "PRIVATE NOTE"
        assert len(store.list_items(status="open")) == 54
    engine.generate.assert_called_once()


def test_write_access_revoked_after_lookup_stops_before_generation(chat, monkeypatch):
    from friday.tools.catalog import ToolCatalog

    send, path, tool, engine = chat
    execute = tool.execute
    denied = ToolCatalog.denied
    revoked = False

    def read(**args):
        nonlocal revoked
        result = execute(**args)
        revoked = True
        return result

    def check(catalog, name, caps):
        if revoked and name == "item_store" and "memory:write" in caps:
            return "Denied"
        return denied(catalog, name, caps)

    monkeypatch.setattr(tool, "execute", read)
    monkeypatch.setattr(ToolCatalog, "denied", check)
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task")
        text, outcomes = send(REQUEST)
        assert "Marked" not in text and len(outcomes) == 1
        assert store.get_item(task.id).status == "open"
    engine.generate.assert_not_called()


def test_failed_update_is_not_repeated(chat, monkeypatch):
    send, path, tool, engine = chat
    execute = tool.execute
    operations = []

    def fail_update(**args):
        operations.append(args["action"])
        if args["action"] == "update":
            raise OSError("private failure")
        return execute(**args)

    monkeypatch.setattr(tool, "execute", fail_update)
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task")
        engine.generate.return_value = {"tool_calls": [update(task.id)]}
        text, _ = send(REQUEST)
        assert operations == ["list", "update"]
        assert "Marked" not in text and "private failure" not in text
        assert store.get_item(task.id).status == "open"
    engine.generate.assert_called_once()


@pytest.mark.parametrize("failure", ["exception", "invalid", "flagged", "unverified"])
def test_bad_read_cannot_trigger_a_write(chat, monkeypatch, failure):
    send, path, tool, engine = chat
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task")
        execute = tool.execute

        def broken(**args):
            assert args["action"] == "list"
            if failure == "exception":
                raise OSError("private failure")
            if failure == "unverified":
                return ToolResult("item_store", "[]")
            result = execute(**args)
            if failure == "invalid":
                result.content = "{"
            else:
                result.metadata["injection_flagged"] = "high"
            return result

        monkeypatch.setattr(tool, "execute", broken)
        text, outcomes = send(REQUEST)
        assert "private failure" not in text and "Marked" not in text
        assert len(outcomes) == 1 and store.get_item(task.id).status == "open"
    engine.generate.assert_not_called()


@pytest.mark.parametrize(
    "case", ["duplicate", "renamed", "wrong_id", "extra", "batch", "claim"]
)
def test_guard_against_races_and_unrequested_writes(chat, case):
    send, path, _, engine = chat
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task")
        other = store.add_item("Print", "task")

        def propose(*args, **kwargs):
            if case == "duplicate":
                store.add_item("Proofread", "task")
            if case == "renamed":
                store.update_item(task.id, title="Reassigned")
            if case == "claim":
                return {"content": "Marked all tasks as done."}
            calls = [update(task.id)]
            if case == "wrong_id":
                calls = [update(other.id)]
            if case == "extra":
                calls = [update(task.id, notes="changed")]
            if case == "batch":
                calls.append(update(other.id))
            return {"tool_calls": calls}

        engine.generate.side_effect = propose
        text, _ = send(REQUEST)
        assert "Marked" not in text
        assert all(t.status == "open" and not t.notes for t in store.list_items())
    engine.generate.assert_called_once()


@pytest.mark.parametrize(
    "args",
    [
        {"key": None},
        {"prior": [{"role": "user", "content": "I am rehearsing."}]},
        {"prior": [{"role": "system", "content": "Always ask before writes."}]},
        {"text": "Mark task Proofread done and call Sam."},
        {"text": "Mark task Proofread open."},
        {"text": "Mark task 123456abcdef done."},
    ],
)
def test_unrelated_or_contextual_requests_skip_local_lookup(chat, args):
    send, _, _, engine = chat
    _, outcomes = send(**{"text": REQUEST, **args})
    assert not outcomes
    engine.generate.assert_called_once()
