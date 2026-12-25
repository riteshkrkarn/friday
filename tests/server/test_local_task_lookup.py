"""Exercise the verified local read and write against a temporary Today DB."""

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
@pytest.mark.parametrize("status", ["open", "in_progress"])
def test_only_the_verified_task_changes_locally(chat, stream, status):
    send, path, _, engine = chat
    with ItemStore(path) as store:
        task = store.add_item(
            "ProofRead",
            "task",
            status=status,
            notes="PRIVATE NOTE",
            due_date="2031-04-01",
        )
        for i in range(54):
            store.add_item(
                f"Unrelated {i}", "task", due_date="2031-05-05", notes="Proofread"
            )
        text, outcomes = send(REQUEST, stream=stream)
        assert text == f"Marked `{task.title}` (`{task.id}`) as done."
        assert len(outcomes) == 2 and all(o["status"] == "success" for o in outcomes)
        saved = store.get_item(task.id)
        assert saved.to_dict() == {
            **task.to_dict(),
            "status": "done",
            "updated_at": saved.updated_at,
        }
        assert len(store.list_items(status="open")) == 54
    engine.generate.assert_not_called()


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
        text, _ = send(REQUEST)
        assert operations == ["list", "update"]
        assert "Marked" not in text and "private failure" not in text
        assert store.get_item(task.id).status == "open"
    engine.generate.assert_not_called()


def test_change_receipt_failure_rolls_back_the_update(chat):
    send, path, _, engine = chat
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task")
        # Fail after the SQL UPDATE, before the change can be committed.
        store._conn.execute(
            """CREATE TRIGGER reject_receipt BEFORE INSERT ON item_change_receipts
               BEGIN SELECT RAISE(ABORT, 'private storage failure'); END"""
        )
        text, outcomes = send(REQUEST)
        assert "Marked" not in text and "private storage failure" not in text
        assert [o["status"] for o in outcomes] == ["success", "failure"]
        assert store.get_item(task.id).to_dict() == task.to_dict()
    engine.generate.assert_not_called()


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
    "case",
    ["duplicate", "renamed", "edited", "archived", "retyped", "deleted", "superseded"],
)
def test_change_between_lookup_and_write_is_not_overwritten(chat, monkeypatch, case):
    send, path, tool, engine = chat
    execute = tool.execute
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task")
    expected = []

    def race(**args):
        if args["action"] == "update":
            with ItemStore(path) as other:
                if case == "duplicate":
                    other.add_item("proofread", "task")
                elif case == "deleted":
                    other.delete_item(task.id)
                elif case == "superseded":
                    scope = args["_completion"][2]
                    assert other.begin_chat_attempt(scope, "new-attempt")
                else:
                    changes = {
                        "renamed": {"title": "Reassigned"},
                        "edited": {"notes": "New detail"},
                        "archived": {"status": "archived"},
                        "retyped": {"item_type": "project"},
                    }
                    other.update_item(task.id, **changes[case])
                expected.extend(i.to_dict() for i in other.list_items())
        return execute(**args)

    monkeypatch.setattr(tool, "execute", race)
    text, outcomes = send(REQUEST)
    assert "Marked" not in text and len(outcomes) == 2
    assert outcomes[-1]["status"] == "failure"
    with ItemStore(path) as store:
        assert [i.to_dict() for i in store.list_items()] == expected
    engine.generate.assert_not_called()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "case", ["failed", "fabricated", "mismatch", "changed", "no_receipt", "unknown"]
)
def test_unverified_updates_never_report_success(chat, monkeypatch, stream, case):
    send, path, tool, engine = chat
    execute = tool.execute
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task")
    actions = []

    def fault(**args):
        actions.append(args["action"])
        if args["action"] == "list":
            return execute(**args)
        if case == "failed":
            return ToolResult("item_store", "private error", success=False)
        if case == "fabricated":
            # Even a matching row saved by a different writer is not our receipt.
            with ItemStore(path) as other:
                row = other.update_item(task.id, status="done")
            return ToolResult("item_store", json.dumps(row.to_dict()))
        result = execute(**args)
        if case == "mismatch":
            result.content = json.dumps(
                {**json.loads(result.content), "id": "aaaaaaaaaaaa"}
            )
        elif case == "changed":
            with ItemStore(path) as other:
                other.update_item(task.id, status="open")
        elif case == "unknown":
            result.metadata["outcome_unknown"] = True
        return result

    if case == "no_receipt":
        monkeypatch.setattr(ItemStore, "save_chat_action_receipt", lambda *args: False)
    monkeypatch.setattr(tool, "execute", fault)
    text, outcomes = send(REQUEST, stream=stream)
    assert "Marked" not in text and "private error" not in text
    assert actions == ["list", "update"]
    assert outcomes[-1]["status"] == ("failure" if case == "failed" else "unknown")
    with ItemStore(path) as store:
        expected = "open" if case in ("failed", "changed") else "done"
        assert store.get_item(task.id).status == expected
    engine.generate.assert_not_called()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("case", ["confirmed", "lost", "reopened", "failed"])
def test_retry_cannot_apply_the_write_again(chat, monkeypatch, stream, case):
    send, path, tool, engine = chat
    execute = tool.execute
    with ItemStore(path) as store:
        task = store.add_item("Proofread", "task")
    writes = []

    def intercept(**args):
        if args["action"] == "update":
            writes.append(args["id"])
            if case == "failed":
                return ToolResult("item_store", "failed", success=False)
            if case == "lost":
                execute(**args)
                raise OSError("lost after commit")
        return execute(**args)

    monkeypatch.setattr(tool, "execute", intercept)
    text, _ = send(REQUEST, stream=stream)
    assert ("Marked" in text) == (case in ("confirmed", "reopened"))
    engine.generate.assert_not_called()
    with ItemStore(path) as store:
        assert store.get_item(task.id).status == (
            "open" if case == "failed" else "done"
        )
        if case == "reopened":
            store.update_item(task.id, status="open")
        before_retry = store.get_item(task.id).to_dict()
    # Try to repeat the write through the existing model-assisted retry path.
    engine.generate.side_effect = [
        {"tool_calls": [update(task.id)]},
        {"content": "Marked the task as done."},
    ]
    reply, outcomes = send(
        REQUEST,
        stream=stream,
        unresolved=case in ("lost", "failed"),
        warning="earlier outcomes could not be verified",
    )
    assert outcomes[-1]["status"] == "failure"
    if case != "confirmed":
        assert "Marked" not in reply
    assert writes == [task.id]
    with ItemStore(path) as store:
        assert store.get_item(task.id).to_dict() == before_retry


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
