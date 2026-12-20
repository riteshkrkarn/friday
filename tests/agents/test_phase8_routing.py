from datetime import date

import pytest

from openjarvis.agents.specialists.routing import route
from openjarvis.core.types import Message, Role

DAY = date(2027, 1, 20)


@pytest.mark.parametrize(
    "text",
    [
        "Hello",
        "Don't delegate: plan my week",
        "Plan my week and delete all tasks",
        "save a task called plan my week",
        "read https://example.com/plan",
        "show my morning brief",
        "compare these links: https://example.com",
    ],
)
def test_other_workflows_do_not_delegate(text):
    assert route(text, DAY) is None


@pytest.mark.parametrize(
    "text",
    [
        "delegate: delete my tasks",
        "plan my day in 0 sessions",
        "plan my week in 20 sessions",
        "Compare these opportunities: https://a.com https://a.com",
        "Research internships: file:///private",
        "Review my portfolio: send it",
        "Plan my week using links: https://a.com and email me",
        "Research internships: https://user:secret@a.com/",
        "Research internships: https://a.com https://b.com https://c.com https://d.com",
    ],
)
def test_unsupported_or_ambiguous_requests_ask(text):
    result = route(text, DAY)
    assert result.clarification and not result.roles


def test_roles_and_context_are_bounded():
    task = route(
        "Please plan my week in 4 sessions using these links: https://a.com", DAY
    )
    assert task.roles == ("workload", "research", "planner")
    assert task.sessions == 4 and task.urls == ("https://a.com",)
    assert route("Prepare my weekly review", DAY).roles == (
        "workload",
        "portfolio",
        "planner",
    )
    assert route("Review my portfolio", DAY).roles == ("portfolio",)
    prior = [
        Message(role=Role.USER, content="plan my day"),
        Message(role=Role.ASSISTANT, content="Research internships: https://a.com"),
    ]
    revised = route("Make that a 2-session plan", DAY, prior)
    assert (revised.days, revised.sessions, revised.urls) == (1, 2, ())
    prior.append(Message(role=Role.USER, content="Don't use any tools"))
    assert not route("Plan my week", DAY, prior).roles


def test_revision_chain_preserves_scope_without_silent_web_access():
    def user(text):
        return Message(role=Role.USER, content=text)

    past = [user("delegate: Plan my day"), user("Make it 2 sessions")]
    assert route("Make that 4 sessions", DAY, past).days == 1
    linked = [user("plan my week using links: https://example.com/job")]
    assert route("make that 3 sessions", DAY, linked).clarification
    allowed = route("make that 3 sessions using the same links", DAY, linked)
    assert allowed.urls == ("https://example.com/job",)
    assert allowed.sessions == 3 and allowed.days == 7
    linked.append(user("Tell me a joke"))
    assert not route("make that 1 session using the same links", DAY, linked).roles
    assert not route("Make that a 2-session plan", DAY).roles
    assert not route("Make it 1 session", DAY, [user("Make it 3 sessions")] * 50).roles


def test_explicit_revisions_preserve_the_exact_link_including_punctuation():
    links = ("https://example.com/jobs?tags=art,math", "https://example.org/job!")
    prior = [
        Message(role=Role.USER, content="Plan my week using links: " + ", ".join(links))
    ]
    follow = "Make it 2 sessions using the same links"
    assert route(follow, DAY, prior).urls == links
    prior.append(Message(role=Role.USER, content=follow + "."))
    assert route("Make it 3 sessions", DAY, prior).clarification
    assert route("Make it 3 sessions using the same links", DAY, prior).urls == links
    assert route(follow + " using links: https://new.test", DAY, prior).clarification
