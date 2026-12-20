from datetime import date, datetime
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from openjarvis.agents.daily import reports_for
from openjarvis.reminders.scheduler import DailyReminderScheduler
from openjarvis.reminders.service import DeliveryReport
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday


@pytest.mark.parametrize("stream", [False, True])
def test_suggestions_and_delivery_history_are_local_read_only(tmp_path, stream):
    path = tmp_path / "items.db"
    app, engine = friday(path)
    with TestClient(app) as client:
        item = client.post(
            "/v1/items",
            json={
                "title": "Internship review",
                "item_type": "task",
                "due_date": date.today().isoformat(),
            },
        ).json()
        text = ask(client, "What do you suggest today?", stream).text
        assert item["title"] in text and "still active" in text
        assert (
            "no scheduled attempts"
            in ask(client, "Show my reminder activity", stream, "b").text.lower()
        )
        send = Mock(
            return_value=DeliveryReport(
                delivered_via=["web"], failed_channels={"email": "private address"}
            )
        )
        job = DailyReminderScheduler(
            db_path=str(path),
            clock=lambda: datetime.now().replace(hour=16),
            deliver=send,
        )
        assert job.check()
        response = ask(client, "Show my suggestions and reminder activity", stream, "c")
        assert "partial" in response.text and "web" in response.text
        assert "email" in response.text and "private address" not in response.text
        send.assert_called_once()
        client.patch(
            "/v1/repetitions/assistance", json={"version": 0, "suggestions": False}
        ).raise_for_status()
        muted = ask(client, "What do you suggest?", stream, "d")
        assert "turned off" in muted.text and item["title"] not in muted.text
        assert client.get("/v1/items").json()["items"] == [item]
        assert not reports_for("approve my suggestions")
        assert not reports_for("send my reminders")
    engine.generate.assert_not_called()
