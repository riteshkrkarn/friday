from datetime import date, timedelta

from openjarvis.agents.specialists.planning import (
    PlanningAgent,
    PortfolioAgent,
    WorkloadAgent,
)
from openjarvis.agents.specialists.sources import Evidence, Record, SourceError

DAY = date(2027, 1, 20)


def item(key, offset=None, state="open", kind="task"):
    due = DAY + timedelta(days=offset) if offset is not None else None
    return Record(key, key, kind, state, due)


def test_capacity_conflicts_cutoff_and_in_progress():
    rows = [
        item("lab", 0),
        item("late", -1),
        item("next", 7),
        item("exam", 6),
        item("reading"),
        item("internship", state="in_progress"),
    ]
    evidence = {i.id: i for i in rows}
    result = WorkloadAgent().run(
        lambda key: Evidence(tuple(i for i in rows if i.status == key)), DAY, 7
    )
    assert result.ids == ("late", "lab", "exam", "internship", "reading")
    plan = PlanningAgent().run(tuple(evidence[i] for i in result.ids), DAY, 7, 3)
    assert [s.day for s in plan.sessions] == [DAY, DAY, DAY + timedelta(days=4)]
    assert plan.waiting == 2 and plan.crowded == (DAY,)
    assert not PlanningAgent().run((), DAY, 1, 3).sessions


def test_independent_reads_keep_partial_evidence():
    def read(key):
        if key == "open":
            raise SourceError("unavailable")
        return Evidence((item("research", 1, "in_progress"),), truncated=True)

    result = WorkloadAgent().run(read, DAY, 7)
    assert result.ids == ("research",) and len(result.gaps) == 2


def test_portfolio_ignores_unfinished_projects_and_routine_tasks():
    items = (
        item("finished", None, "done", "project"),
        item("task", 2, "done"),
        item("ongoing", None, "open", "project"),
    )
    assert PortfolioAgent().run(lambda _: Evidence(items)).ids == ("finished",)
