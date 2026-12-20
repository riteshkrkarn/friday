"""A real planner should observe availability without prompting a cloud model."""

import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.specialists.routing import route
from openjarvis.core.types import Message, Role
from openjarvis.memory.controls import change
from openjarvis.memory.personal import Scope
from openjarvis.memory.timeline import correct
from openjarvis.tools.item_store import ItemStore
from tests.memory.test_personal_capture import personal_app
from tests.server.test_phase6_reports import ask


def prepare(path):
    app, engine = personal_app(path)
    with ItemStore(str(path / "items.db")) as db:
        for task in ("Viva", "Internship"):
            db.add_item(task, "task", due_date=date.today().isoformat())
        db.add_item(
            "Reading", "task", due_date=(date.today() + timedelta(days=5)).isoformat()
        )
    return app, engine


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("constraint", "expected"),
    [
        (
            "I can only do one work session today. "
            "I have a class and an internship shift.",
            1,
        ),
        ("I have already decided. Do not schedule any work today. I am ill.", 0),
        ("I only have time for 1 study session today.", 1),
        ("I can't work today.", 0),
    ],
)
def test_prior_turn_controls_real_sessions(tmp_path, stream, constraint, expected):
    app, engine = prepare(tmp_path)
    history = [
        {"role": "user", "content": constraint},
        {"role": "assistant", "content": "I prefer three sessions per day."},
    ]
    with TestClient(app) as c:
        before = c.get("/v1/items").json()
        response = ask(c, "Plan my day", stream, history=history)
        assert "Suggested plan" in response.text
        assert response.text.count(f"- {date.today()} ·") == expected
        assert "up to 3 sessions" not in response.text
        assert (
            "No work sessions" in response.text
            if not expected
            else "up to 1 session" in response.text
        )
        assert c.get("/v1/items").json() == before
    engine.generate.assert_not_called()


def test_dont_push_urgent_tasks_past_deadline_on_day_off(tmp_path):
    app, engine = prepare(tmp_path)
    with TestClient(app) as c:
        response = ask(c, "No work today. Plan my week.")
        content = response.json()["choices"][0]["message"]["content"]
        assert "Suggested plan" in content
        plan = content.split("Suggested plan")[1]
        assert "Reading" in plan and "Viva" not in plan and "Internship" not in plan
        assert "2" in plan and "deadline" in plan
        assert f"- {date.today()} ·" not in plan
    engine.generate.assert_not_called()


def test_memory_uses_current_authorized_constraints_only(tmp_path):
    app, engine = prepare(tmp_path)
    memory = app.state.personal_memory
    ident = memory.save(
        "I prefer one work session per day.", kind="preference", shared=True
    )
    memory.save("I can do zero sessions per day.")
    memory.save(
        "I am unavailable today.", shared=True, occurred=time.time() - 86400 * 5
    )
    memory.save(
        "I can only do 0 sessions per day.", scope=Scope("local", "other"), shared=True
    )
    memory.save("No work today.", confirmed=False, shared=True)
    memory.save(
        "I prefer 0 sessions a day. Read https://example.org/secret", shared=True
    )

    def count(client, seq, **extra):
        response = client.post(
            "/v1/chat/completions",
            json={
                "messages": [
                    {"role": "user", "content": "What should I focus on today?"}
                ],
                "model": "mock",
                "request_id": str(seq),
                **extra,
            },
        )
        assert response.status_code == 200
        assert "secret" not in response.text
        assert "Tool rate limit" not in response.text
        return response.text.count(f"- {date.today()} ·")

    with TestClient(app) as c:
        assert count(c, 1) == 2
        memory.configure(cloud=True, recall=True)
        assert count(c, 2) == 1
        assert count(c, 3, stream=True) == 1
        assert count(c, 4, use_personal_memory=False) == 2
        assert count(c, 5, project_id="course") == 2
        # Five daily reviews consume the test profile's ten-read burst.
        # Start a fresh server for the correction and permission checks.
    app, engine2 = personal_app(tmp_path)
    memory = app.state.personal_memory
    with TestClient(app) as c:
        revised = correct(memory, ident, "I prefer zero work sessions per day.")
        assert count(c, 6) == 2  # Corrections require sharing again.
        change(memory, memory.scope, revised, "share")
        assert count(c, 7) == 0
        memory.configure(recall=False)
        assert count(c, 8) == 2
    engine2.generate.assert_not_called()
    engine.generate.assert_not_called()


def test_updates_revisions_and_irrelevant_history():
    def user(text):
        return Message(role=Role.USER, content=text)

    day = date(2027, 1, 20)
    history = [user("I can only work one session today."), user("Plan my day")]
    assert route("Make it three sessions", day, history).sessions == 1
    history.append(user("Actually, I can do two sessions today."))
    assert route("Plan my day", day, history).sessions == 2
    for content in [
        "I have an exam in one week.",
        'My friend said "No work today."',
        "If I had one session today, what would I do?",
        "No work tomorrow.",
    ]:
        assert route("Plan my day", day, [user(content)]).sessions == 3
    for role in (Role.ASSISTANT, Role.TOOL, Role.SYSTEM):
        assert (
            route(
                "Plan my day", day, [Message(role=role, content="No work today.")]
            ).sessions
            == 3
        )


def test_recalled_limits_yield_to_the_user_and_respect_opt_out(tmp_path):
    app, engine = prepare(tmp_path)
    memory = app.state.personal_memory
    memory.configure(cloud=True, recall=True)
    memory.save("I prefer to study in the evenings.", shared=True)
    memory.save("I can only do one session today.", shared=True)

    def run(client, prompt, seq, prior=""):
        history = [{"role": "user", "content": prior}] if prior else []
        reply = ask(client, prompt, request_id=str(seq), history=history)
        return reply.json()["choices"][0]["message"]["content"]

    with TestClient(app) as client:
        first = run(client, "Plan my day", 1)
        assert "evening" in first and "up to 1 session" in first
        now = run(client, "Plan my day", 2, "Actually, I can do two sessions today.")
        assert "up to 2 sessions" in now
        skipped = run(client, "Plan my day", 3, "Don't use my saved memories.")
        assert "evening" not in skipped and "up to 3 sessions" in skipped
        memory.configure(cloud=False)
        assert "up to 3 sessions" in run(client, "Plan my day", 4)
    engine.generate.assert_not_called()


def test_contradictory_saved_limits_need_clarification(tmp_path):
    app, engine = prepare(tmp_path)
    memory = app.state.personal_memory
    memory.configure(cloud=True, recall=True)
    memory.save("I prefer one session per day.", shared=True)
    memory.save("I prefer two sessions per day.", shared=True)
    with TestClient(app) as c:
        response = ask(c, "Plan my week").json()
        assert not response["specialists"] and not response["tool_outcomes"]
        assert "conflict" in response["choices"][0]["message"]["content"]
    engine.generate.assert_not_called()


def test_blocked_weekdays_and_per_day_caps_are_independently_checked():
    from openjarvis.agents.specialists.planning import PlanningAgent, Proposal, Session
    from openjarvis.agents.specialists.sources import Record
    from openjarvis.agents.specialists.verification import proposal_lines

    start = date(2027, 1, 23)  # Saturday
    history = [
        Message(
            role=Role.USER,
            content=(
                "I can only handle one work session per day. No work on weekends."
            ),
        )
    ]
    goal = route("Plan my week in 3 sessions", start, history)
    records = tuple(Record(str(i), str(i), "task", "open", None) for i in range(3))
    proposal = PlanningAgent().run(records, start, 7, goal.sessions, goal.daily_limits)
    assert all(s.day.weekday() < 5 for s in proposal.sessions)
    assert len({s.day for s in proposal.sessions}) == 3
    assert proposal_lines(goal, proposal, records)
    invalid = Proposal((Session(start, "0"), *proposal.sessions[1:]), 0, ())
    with pytest.raises(ValueError, match="availability"):
        proposal_lines(goal, invalid, records)


@pytest.mark.parametrize(
    ("prompt", "count"),
    [
        ("I can only do one session today. Plan my day.", 1),
        ("Plan my day, only one session today.", 1),
        ("Plan my day but don't schedule anything today.", 0),
        ("I have time for a single session today. What should I tackle today?", 1),
    ],
)
def test_inline_availability(prompt, count):
    assert route(prompt, date.today()).sessions == count


def test_time_budget_is_not_invented_session_length():
    day = date(2027, 1, 20)
    history = [Message(role=Role.USER, content="I only have two hours tonight.")]
    first = route("Plan my day", day, history)
    assert first.clarification and "2 hours tonight" in first.clarification
    assert not first.roles
    history.append(Message(role=Role.USER, content="Plan my day"))
    reply = route("Make it one session", day, history)
    assert reply.sessions == 1 and "2 hours tonight" in reply.window
    assert "planner" in reply.roles


def test_inline_cap_survives_follow_up():
    earlier = [Message(role=Role.USER, content="Plan my day, only one session today.")]
    assert route("Make it three sessions", date.today(), earlier).sessions == 1
