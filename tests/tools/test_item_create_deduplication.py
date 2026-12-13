"""Repeated item creation within a single agent run must not duplicate records."""

import concurrent.futures
import json
import threading

from openjarvis.core.types import ToolCall, ToolResult
from openjarvis.tools._stubs import ToolExecutor, ToolSpec
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


def _call(arguments, call_id="call"):
    return ToolCall(id=call_id, name="item_store", arguments=json.dumps(arguments))


def test_repeated_and_concurrent_creates_are_reused_within_one_run(tmp_path):
    path = str(tmp_path / "items.db")
    executor = ToolExecutor([ItemStoreTool(path)])
    executor.begin_session()
    args = {"action": "add", "title": "Demo", "item_type": "task"}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(executor.execute, [_call(args, "a"), _call(args, "b")]))
    assert all(result.success for result in results)
    assert json.loads(results[0].content)["id"] == json.loads(results[1].content)["id"]
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1

    executor.begin_session()
    assert executor.execute(_call(args)).success
    with ItemStore(path) as store:
        assert len(store.list_items()) == 2


def test_explicit_duplicates_and_different_items_are_allowed(tmp_path):
    path = str(tmp_path / "items.db")
    executor = ToolExecutor([ItemStoreTool(path)])
    executor.begin_session(["Create two identical tasks and another task with different notes"])
    args = {"action": "add", "title": "Demo", "item_type": "task"}
    assert executor.execute(_call(args)).success
    assert executor.execute(_call({**args, "allow_duplicate": True})).success
    assert executor.execute(_call({**args, "notes": "Different"})).success
    with ItemStore(path) as store:
        assert len(store.list_items()) == 3


def test_model_cannot_authorize_its_own_duplicate_or_exceed_requested_count(tmp_path):
    path = str(tmp_path / "items.db")
    executor = ToolExecutor([ItemStoreTool(path)])
    args = {"action": "add", "title": "Demo", "item_type": "task", "allow_duplicate": True}
    executor.begin_session(["Save my task"])
    first = executor.execute(_call(args, "a"))
    second = executor.execute(_call(args, "b"))
    assert first.success and second.success and second.metadata["deduplicated"]
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1

    executor.begin_session(["Create two identical tasks"])
    results = [executor.execute(_call(args, str(index))) for index in range(3)]
    assert all(result.success for result in results)
    assert results[2].metadata["deduplicated"]
    with ItemStore(path) as store:
        assert len(store.list_items()) == 3


def test_negated_duplicate_request_does_not_authorize_another_item(tmp_path):
    path = str(tmp_path / "items.db")
    executor = ToolExecutor([ItemStoreTool(path)])
    executor.begin_session(["Do not create two identical tasks; save one task"])
    args = {"action": "add", "title": "Demo", "allow_duplicate": True}
    assert executor.execute(_call(args, "a")).success
    assert executor.execute(_call(args, "b")).metadata["deduplicated"]
    with ItemStore(path) as store:
        assert len(store.list_items()) == 1


def test_duplicate_authorization_is_limited_to_requested_category_and_one_group(tmp_path):
    path = str(tmp_path / "items.db")
    executor = ToolExecutor([ItemStoreTool(path)])
    executor.begin_session(["Create two identical tasks"])
    project = {"action": "add", "title": "Project", "item_type": "project", "allow_duplicate": True}
    task_a = {"action": "add", "title": "Task A", "item_type": "task", "allow_duplicate": True}
    task_b = {"action": "add", "title": "Task B", "item_type": "task", "allow_duplicate": True}
    assert executor.execute(_call(project, "p1")).success
    assert executor.execute(_call(project, "p2")).metadata["deduplicated"]
    assert executor.execute(_call(task_a, "a1")).success
    assert executor.execute(_call(task_a, "a2")).success
    assert executor.execute(_call(task_b, "b1")).success
    assert executor.execute(_call(task_b, "b2")).metadata["deduplicated"]
    with ItemStore(path) as store:
        assert len(store.list_items(item_type="project")) == 1
        assert len(store.list_items(item_type="task")) == 3


def test_failed_validation_can_be_retried(tmp_path):
    path = str(tmp_path / "items.db")
    executor = ToolExecutor([ItemStoreTool(path)])
    executor.begin_session()
    invalid = {"action": "add", "title": "Demo", "due_date": "invalid"}
    assert not executor.execute(_call(invalid)).success
    assert executor.execute(_call({**invalid, "due_date": "2030-01-02"})).success


def test_timed_out_create_is_not_repeated_while_outcome_is_unknown():
    started = threading.Event()
    release = threading.Event()

    class SlowItemTool(ItemStoreTool):
        calls = 0

        @property
        def spec(self):
            return ToolSpec(name="item_store", description="test", timeout_seconds=0.05)

        def execute(self, **kwargs):
            self.calls += 1
            started.set()
            release.wait(timeout=5)
            return ToolResult(tool_name="item_store", content="created")

    tool = SlowItemTool()
    executor = ToolExecutor([tool])
    executor.begin_session()
    args = {"action": "add", "title": "Demo"}
    try:
        first = executor.execute(_call(args, "a"))
        assert started.wait(timeout=1)
        second = executor.execute(_call(args, "b"))
        assert not first.success and first.metadata["outcome_unknown"]
        assert second.metadata["deduplicated"]
        assert second.metadata["outcome_unknown"]
        assert tool.calls == 1
    finally:
        release.set()


def test_cancelled_queued_tool_does_not_start(tmp_path, monkeypatch):
    from openjarvis.tools import _stubs

    cancelled = threading.Event()
    path = str(tmp_path / "items.db")
    executor = ToolExecutor([ItemStoreTool(path)])
    executor._cancel_event = cancelled

    def submit_after_cancel(func):
        cancelled.set()
        future = concurrent.futures.Future()
        future.set_result(func())
        return future

    monkeypatch.setattr(_stubs._TOOL_RUNNER, "submit", submit_after_cancel)
    result = executor.execute(_call({"action": "add", "title": "Demo"}))
    assert not result.success
    assert result.metadata["cancelled"]
    with ItemStore(path) as store:
        assert store.list_items() == []
