"""Exercise conversational requests through the real chat and Today handlers."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.specialists.routing import route
from openjarvis.tools.item_store import ItemStore
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday


@pytest.mark.parametrize(
    ("prompt", "roles", "expected"),
    [
        (
            "What should I work on today after class?",
            ("workload", "planner"),
            "after class",
        ),
        (
            "I have three free evenings this week. "
            "Can you fit my internship and college work around those?",
            ("workload", "planner"),
            "up to 3 sessions",
        ),
        (
            "Can you go over my week and tell me what I missed?",
            ("workload", "portfolio", "planner"),
            "Capstone",
        ),
        (
            "Which of my finished projects should I put on my resume?",
            ("portfolio",),
            "Capstone",
        ),
    ],
)
@pytest.mark.parametrize("stream", [False, True])
def test_conversational_requests_use_verified_specialists(
    tmp_path, prompt, roles, expected, stream
):
    path = tmp_path / "items.db"
    app, engine = friday(path)
    engine.generate.return_value = {"content": "unverified answer", "usage": {}}
    with ItemStore(str(path)) as db:
        db.add_item("Viva", "task", due_date=date.today().isoformat())
        db.add_item("Capstone", "project", status="done")
        db.add_item("Prize", "achievement", status="done")
    with TestClient(app) as client:
        before = client.get("/v1/items").json()
        reply = ask(client, prompt, stream)
        assert expected in reply.text
        if stream:
            assert reply.text.count("event: specialist_progress") == 2 * len(roles)
        else:
            assert [s["role"] for s in reply.json()["specialists"]] == list(roles)
        if roles == ("portfolio",):
            assert "Prize" not in reply.text and "Viva" not in reply.text
        if "workload" in roles:
            assert "Viva" in reply.text
        if "evenings" in prompt:
            assert "evening" in reply.text
        assert before == client.get("/v1/items").json()
    engine.generate.assert_not_called()


@pytest.mark.parametrize(
    ("text", "kind", "capacity"),
    [
        ("Friday, could you please plan my week in four sessions?", "plan", 4),
        ("What should I prioritize after class today?", "plan", 3),
        ("Could you plan my day after work?", "plan", 3),
        ("Can you help me figure out what to work on this week?", "plan", 5),
        ("I've got two free evenings. Help me organize my coursework.", "plan", 2),
        ("Could you walk me through my week?", "weekly", 5),
        ("What did I miss this week?", "weekly", 5),
        ("Which completed projects should I include in my CV?", "portfolio", 5),
        ("Help me improve my portfolio", "portfolio", 5),
    ],
)
def test_paraphrases(text, kind, capacity):
    plan = route(text, date.today())
    assert plan and (plan.kind, plan.sessions) == (kind, capacity)


@pytest.mark.parametrize(
    "text",
    [
        "Don't tell me what I should work on today.",
        "What should I work on today and send it to my boss?",
        "Explain the phrase 'what did I miss this week?'",
        "My friend asked what should I work on today?",
        "I have three free evenings this week.",
        "I have free evenings. Can you book a class?",
        "Which projects should I delete from my resume?",
        "What should I work on today without using tools?",
        "What should I work on tomorrow?",
        "How do I plan a week in Python?",
    ],
)
def test_unrelated_or_mixed_requests_stay_out_of_specialists(text):
    assert route(text, date.today()) is None
