from datetime import date

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.daily import reports_for
from openjarvis.reminders.service import WebNotificationStore
from openjarvis.tools.item_store import ItemStore
from tests.server.test_phase6_stores import friday


def ask(c, text, stream=False, request_id="reports", history=()):
    r = c.post(
        "/v1/chat/completions",
        json={
            "model": "mock",
            "stream": stream,
            "request_id": request_id,
            "messages": [*history, {"role": "user", "content": text}],
        },
    )
    assert r.status_code == 200, r.text
    return r


@pytest.mark.parametrize("stream", [False, True])
def test_daily_workflow_uses_live_preferences_and_never_delivers(tmp_path, stream):
    path = tmp_path / "items.db"
    app, engine = friday(path)
    with ItemStore(str(path)) as store:
        for title in ("Submit lab", "Review", "Read"):
            store.add_item(title, "task", due_date=date.today().isoformat())
        store.add_item("Hidden assignment", "task")
    with WebNotificationStore(str(path)) as web:
        web.push("Notification", "Call Sam")
    with TestClient(app) as client:
        client.post(
            "/v1/brief/preferences", json={"exclude": "open_tasks"}
        ).raise_for_status()
        for _ in range(2):
            r = ask(
                client,
                "Show my morning brief, reminders, notifications "
                "and routine suggestions",
                stream,
                history=[
                    {"role": "user", "content": "Hello"},
                    {"role": "assistant", "content": "Hi"},
                ],
            )
            assert "Submit lab" in r.text and "Call Sam" in r.text
            assert "Hidden assignment" not in r.text
            assert "Preview only" in r.text and "No rule was activated" in r.text
            if stream:
                assert r.text.count("event: tool_call_start") == 4
                assert r.text.count("event: tool_result") == 4
            else:
                assert [v["status"] for v in r.json()["tool_outcomes"]] == [
                    "success"
                ] * 4
        assert client.get("/v1/reminders/notifications").json()["count"] == 1
    engine.generate.assert_not_called()


def test_missing_source_keeps_verified_sections_and_retry_can_recover(
    tmp_path, monkeypatch
):
    path = tmp_path / "items.db"
    app, engine = friday(path)
    with TestClient(app) as c:
        with monkeypatch.context() as m:

            def fail(*args, **kwargs):
                raise OSError("PRIVATE")

            m.setattr("openjarvis.reminders.service.build_reminder_digest", fail)
            r = ask(c, "What needs my attention today?")
            assert r.json()["interruption_reason"] == "partial_report"
            assert (
                "Morning brief" in r.text and "couldn't load Reminder preview" in r.text
            )
            assert "PRIVATE" not in r.text
        assert "Preview only" in ask(c, "What needs my attention today?").text
    engine.generate.assert_not_called()


def test_report_matching_does_not_swallow_mutations_or_negations():
    assert not reports_for("Don't show my reminders")
    assert not reports_for("Show my morning brief and delete tasks")
    assert not reports_for("Send my reminders")
    assert reports_for("Preview reminders") == ["reminder_preview"]
