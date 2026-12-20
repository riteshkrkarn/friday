import threading
from datetime import date

import pytest

from openjarvis.agents.specialists.routing import route
from openjarvis.agents.specialists.sources import SourceError, grant
from openjarvis.tools._stubs import ToolExecutor
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool


def test_capabilities_are_single_use_scoped_and_projected(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as db:
        db.add_item("Lab", "task", notes="Private")
        db.add_item("Demo", "project", status="done")
    executor = ToolExecutor([ItemStoreTool(path)])
    plan = route("Plan my day", date.today())
    results = []
    read = grant(plan, "workload", executor, results)
    data = read("open")
    assert data.records[0].title == "Lab" and "Private" not in str(data)
    for invalid in ("open", "delete", "add", "updates", "1", "get"):
        with pytest.raises(SourceError):
            read(invalid)
    with pytest.raises(SourceError):
        grant(plan, "portfolio", executor, results)("updates")
    assert len(results) == 1
    with ItemStore(path) as db:
        assert len(db.list_items()) == 2


def test_custom_replacements_and_cancelled_work_cannot_run(tmp_path):
    class Other(ItemStoreTool):
        def execute(self, **params):
            pytest.fail("substituted tool")

    for tool in (Other, ItemStoreTool):
        executor = ToolExecutor([tool(str(tmp_path / "items.db"))])
        if tool is ItemStoreTool:
            executor._cancel_event = threading.Event()
            executor._cancel_event.set()
        results = []
        with pytest.raises(SourceError):
            grant(route("plan my day", date.today()), "workload", executor, results)(
                "open"
            )
        assert not results


@pytest.mark.parametrize("content", ["[]", "invalid", '[{"id":"1","status":"open"}]'])
def test_missing_provenance_or_broken_records_fail_closed(
    tmp_path, monkeypatch, content
):
    from openjarvis.core.types import ToolResult

    executor = ToolExecutor([ItemStoreTool(str(tmp_path / "db"))])
    fake = ToolResult(
        "item_store",
        content,
        metadata={
            "_verified_item_source": content != "[]",
            "arguments": {"action": "list", "status": "open", "limit": 25},
        },
    )
    monkeypatch.setattr(executor, "execute", lambda call: fake)
    with pytest.raises(SourceError):
        grant(route("plan my day", date.today()), "workload", executor, [])("open")
    assert not fake.success
