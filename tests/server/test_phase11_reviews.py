"""The decision displayed in Chat is a projection of the verified plan."""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from openjarvis.tools.item_store import ItemStore
from tests.memory.test_personal_capture import personal_app
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday


@pytest.fixture
def chat(tmp_path):
    path = tmp_path / "items.db"
    app, model = friday(path)
    with ItemStore(str(path)) as store, TestClient(app) as client:
        due = store.add_item(
            "Lab [draft] <A>", "task", due_date=date.today().isoformat()
        )
        other = store.add_item("Read", "task", status="in_progress")
        done = store.add_item("Demo", "project", status="done", needs_update=True)
        yield client, due, other, done
    model.generate.assert_not_called()


def test_same_review_in_json_and_stream_with_raw_fallback(chat):
    client, due, other, _ = chat
    command = "Plan my day in one session"
    data = ask(client, command).json()
    review = data["review"]
    assert data["choices"][0]["message"]["content"].count(due.id) == 2
    assert review["sessions"] == [
        {
            "id": due.id,
            "title": due.title,
            "due": due.due_date,
            "status": "open",
            "day": due.due_date,
            "omitted": None,
        }
    ]
    assert [t["id"] for t in review["omitted"]] == [other.id]
    assert review["omitted"][0]["omitted"] == "capacity"
    assert not review["can_save"] and not review["revision"]
    stream = ask(client, command, True, request_id="stream")
    chunks = [
        json.loads(s[6:])
        for s in stream.text.splitlines()
        if s.startswith("data: {") and '"review":' in s
    ]
    assert len(chunks) == 1 and chunks[0]["review"] == review
    assert chunks[0]["choices"][0]["delta"]["content"]


def test_correction_changes_only_the_suggestion(chat):
    client, due, other, _ = chat
    before = client.get("/v1/items").json()
    data = ask(client, "Plan my day").json()
    previous = [
        {"role": "user", "content": "Plan my day"},
        data["choices"][0]["message"],
    ]
    assert len(data["review"]["sessions"]) == 2
    result = ask(client, "Move that to tomorrow", history=previous, request_id="next")
    review = result.json()["review"]
    assert review["revision"]
    assert review["start"] == (date.today() + timedelta(days=1)).isoformat()
    assert review["sessions"][0]["id"] == other.id
    assert review["omitted"][0]["id"] == due.id
    assert review["omitted"][0]["omitted"] == "earlier"
    assert client.get("/v1/items").json() == before


def test_weekly_and_portfolio_use_verified_ids(chat):
    client, _, _, done = chat
    for prompt in ("Prepare my weekly review", "Review my portfolio"):
        review = ask(client, prompt, request_id=prompt.split()[0]).json()["review"]
        assert [t["id"] for t in review["portfolio"]] == [done.id]
    free = ask(client, "No work today. Plan my day.", request_id="zero").json()[
        "review"
    ]
    assert not free["sessions"] and free["limit"] == 0
    assert all(row["omitted"] == "unavailable" for row in free["omitted"])
    assert not ask(client, "Plan my day in 50 sessions").json().get("review")


def test_weekly_constraints_explain_omissions(chat):
    client, due, _, _ = chat
    review = ask(client, "No work today. Plan my week.").json()["review"]
    assert review["daily_caps"] == {date.today().isoformat(): 0}
    assert [(item["id"], item["omitted"]) for item in review["omitted"]] == [
        (due.id, "unavailable")
    ]


def test_incomplete_review_keeps_the_warning_visible(tmp_path):
    path = tmp_path / "items.db"
    app, model = friday(path)
    with ItemStore(str(path)) as store, TestClient(app) as client:
        for index in range(25):
            store.add_item(f"Task {index}", "task")
        data = ask(client, "Plan my day").json()
        assert data["interruption_reason"] == "partial_delegation"
        assert not data.get("review")
        assert "Only the first" in data["choices"][0]["message"]["content"]
    model.generate.assert_not_called()


def test_manual_preference_requires_separate_save(tmp_path):
    app, engine = personal_app(tmp_path)
    app.state.personal_memory.configure(capture=True)
    with TestClient(app) as client:
        first = ask(client, "Plan my day in 2 sessions").json()
        assert first["review"]["can_save"]
        assert not client.get("/v1/personal-memory").json()["records"]
        result = (
            client.post(
                "/v1/personal-memory",
                json={"kind": "preference", "text": "I prefer 2 sessions per day."},
            )
            .raise_for_status()
            .json()
        )
        assert result["confirmed"] and not result["shared"]
        scoped = client.post(
            "/v1/chat/completions",
            json={
                "model": "mock",
                "project_id": "school",
                "messages": [{"role": "user", "content": "Plan my day"}],
            },
        ).json()
        assert not scoped["review"]["can_save"]
    engine.generate.assert_not_called()
