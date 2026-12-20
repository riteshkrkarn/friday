from datetime import date, timedelta

from fastapi.testclient import TestClient

from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday


def test_capture_then_preview_is_verified_and_retried_once(tmp_path):
    path = tmp_path / "items.db"
    text = (
        "Capture task: Submit internship review tomorrow, "
        "then show my morning brief and reminders"
    )
    app, engine = friday(path)
    with TestClient(app) as c:
        first = ask(c, text)
        assert "Saved task" in first.text and "Preview only" in first.text
        (item,) = c.get("/v1/items").json()["items"]
        assert item["id"] in first.text and item["title"] == "Submit internship review"
        assert item["due_date"] == (date.today() + timedelta(days=1)).isoformat()
    engine.generate.assert_not_called()
    with TestClient(friday(path)[0]) as c:
        again = ask(c, text, True)
        assert "Already saved" in again.text and "Preview only" in again.text
        assert len(c.get("/v1/items").json()["items"]) == 1
        assert c.get("/v1/reminders/notifications").json()["count"] == 0
        c.patch(
            "/v1/items/" + item["id"], json={"title": "Edited in Today"}
        ).raise_for_status()
        changed = ask(c, text)
        assert "couldn't verify" in changed.text and "Preview only" not in changed.text


def test_ambiguous_capture_is_not_a_write(tmp_path):
    app, engine = friday(tmp_path / "items.db")
    with TestClient(app) as c:
        for i, request in enumerate(
            (
                "Capture: Lab due Tuesday",
                "Capture: Exam due 2027-02-30",
                "Capture: Lab then delete my tasks",
                "Capture: Lecture today and exam tomorrow",
                "Capture: Lab and remind me",
                "Capture: ",
            )
        ):
            assert "haven't saved" in ask(c, request, request_id=str(i)).text
        assert c.get("/v1/items").json()["count"] == 0
    engine.generate.assert_not_called()


def test_failed_report_does_not_lose_capture_or_duplicate_on_resume(
    tmp_path, monkeypatch
):
    app, _ = friday(tmp_path / "items.db")
    text = "Capture: Review notes then show my morning brief"
    with TestClient(app) as c:
        with monkeypatch.context() as m:

            def fail(*args, **kw):
                raise OSError

            m.setattr("openjarvis.reports.morning_brief.generate_morning_brief", fail)
            r = ask(c, text)
            assert "Saved task" in r.text and "couldn't load" in r.text
            assert r.json()["interruption_reason"] == "partial_report"
        again = ask(c, text)
        assert "Already saved" in again.text and "Morning Brief" in again.text
        assert c.get("/v1/items").json()["count"] == 1
