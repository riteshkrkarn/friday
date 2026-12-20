from datetime import date
from threading import Event
from unittest.mock import Mock

from openjarvis.agents.specialists.coordinator import coordinate
from openjarvis.agents.specialists.planning import PortfolioAgent, Review
from openjarvis.agents.specialists.routing import route
from openjarvis.tools._stubs import ToolExecutor
from openjarvis.tools.item_store import ItemStore
from openjarvis.tools.item_tools import ItemStoreTool

DAY = date(2027, 1, 1)


def setup(path):
    with ItemStore(str(path)) as db:
        db.add_item("Exam", "task", due_date="2027-01-02")
        db.add_item("Demo", "project", status="done")
    return ToolExecutor([ItemStoreTool(str(path))])


def states(result):
    return [s["status"] for s in result.metadata["delegation"]]


def test_local_review_and_independent_failure(tmp_path, monkeypatch):
    engine = Mock()
    executor = setup(tmp_path / "db")
    events = []
    executor._progress_callback = lambda event, payload: events.append(payload)
    plan = route("Prepare my weekly review", DAY)
    result = coordinate(plan, executor, engine)
    assert states(result) == ["complete"] * 3
    assert "Exam" in result.content and "Demo" in result.content
    assert "Exam" not in str(events) and len(events) == 12
    assert [e["status"] for e in events if "role" in e] == ["running", "complete"] * 3
    monkeypatch.setattr(PortfolioAgent, "run", lambda *a: Review(("unverified",)))
    result = coordinate(plan, executor, engine)
    assert states(result) == ["complete", "failed", "complete"]
    assert "unverified" not in result.content and "Exam" in result.content
    assert not executor._source_read_only
    engine.assert_not_called()


def test_missing_source_blocks_only_dependent_planning(tmp_path):
    executor = setup(tmp_path / "db")
    plan = route("Plan my week using links: https://example.com", DAY)
    result = coordinate(plan, executor, Mock())
    assert states(result) == ["complete", "failed", "skipped"]
    assert "Exam" in result.content and "withheld" in result.content
    assert result.metadata["incomplete"]


def test_cancel_stops_further_dispatch(tmp_path):
    executor = setup(tmp_path / "db")
    executor._cancel_event = Event()

    def stop(event, data):
        if event == "tool_result":
            executor._cancel_event.set()

    executor._progress_callback = stop
    result = coordinate(route("Prepare my weekly review", DAY), executor, Mock())
    assert states(result) == ["cancelled", "skipped", "skipped"]
    assert len(result.tool_results) == 1
