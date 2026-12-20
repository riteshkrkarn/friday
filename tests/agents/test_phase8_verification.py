from dataclasses import replace
from datetime import date, timedelta

import pytest

from openjarvis.agents.specialists.planning import Proposal, Review, Session
from openjarvis.agents.specialists.research import Finding, Research
from openjarvis.agents.specialists.routing import Objective
from openjarvis.agents.specialists.sources import Evidence, Record
from openjarvis.agents.specialists.verification import (
    proposal_lines,
    research_lines,
    review_lines,
    reviewed,
)

DAY = date(2027, 4, 21)
PLAN = Objective("plan", DAY, sessions=1, urls=("https://example.com/private?q=key",))
ITEM = Record("one", "Lab\n**done**", "task", "open", DAY)


def test_rejects_unknown_missing_and_conflicting_ids():
    data = {"open": Evidence((ITEM,))}
    for ids in (("two",), (), ("one", "one")):
        with pytest.raises(ValueError):
            reviewed(PLAN, Review(ids), data)
    assert reviewed(PLAN, Review(("one",)), data) == (ITEM,)
    assert "\n" not in review_lines((ITEM,))[0]


def test_plan_must_respect_capacity_ids_and_due_dates():
    valid = Proposal((Session(DAY, "one"),), 0, ())
    assert "Lab" in proposal_lines(PLAN, valid, (ITEM,))[0]
    for proposal in (
        replace(valid, waiting=10),
        replace(valid, sessions=()),
        replace(valid, sessions=(Session(DAY, "two"),)),
        replace(valid, sessions=(Session(DAY + timedelta(days=1), "one"),)),
    ):
        with pytest.raises(ValueError):
            proposal_lines(PLAN, proposal, (ITEM,))


def test_citations_are_rebuilt_from_original_page_and_bad_indexes_fail():
    ledger = {"1": Evidence(page="Apply by 2027-04-23. Open to students.")}
    finding = Finding("1", 0, 1, 1)
    result = Research((finding,), (), {})
    lines, work = research_lines(PLAN, result, ledger)
    assert "students" in str(lines) and "private" not in str(lines)
    assert work[0].due == date(2027, 4, 23)
    with pytest.raises(ValueError):
        research_lines(
            PLAN, replace(result, findings=(replace(finding, excerpt=-1),)), ledger
        )


def test_comparison_orders_sources_and_keeps_conflicts_out_of_scheduling():
    objective = replace(PLAN, urls=("https://a.com", "https://b.com", "https://c.com"))
    pages = {
        "1": "Deadline 2027-04-27.",
        "2": "Due 2027-04-24.",
        "3": "Deadline 2027-04-22. Deadline 2027-04-26.",
    }
    ledger = {key: Evidence(page=page) for key, page in pages.items()}
    findings = tuple(Finding(key, 0, None, 0) for key in ledger)
    lines, work = research_lines(objective, Research(findings, (), {}), ledger)
    assert "Source 2 (2027-04-24) · Source 1 (2027-04-27)" in lines[-2]
    assert "1 of the requested sources" in lines[-1]
    assert work[2].due is None
    assert "needs confirmation" in str(lines)
