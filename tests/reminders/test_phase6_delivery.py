from datetime import date, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.reminders import service
from openjarvis.reminders.delivery import DeliveryConflict, deliver_once
from openjarvis.reminders.scheduler import DailyReminderScheduler
from openjarvis.server.reminder_routes import router
from openjarvis.tools.item_store import ItemStore


def test_delivery_failure_does_not_hide_completed_channels_or_send_on_retry(
    tmp_path, monkeypatch
):
    path = str(tmp_path / "items.db")
    app = FastAPI()
    app.state.friday_items_path = path
    app.include_router(router)
    with ItemStore(path) as items:
        items.add_item("Lab", "task", due_date=date.today().isoformat())
    email = MagicMock()
    email.send.return_value = True
    monkeypatch.setattr(service, "_default_email_channel", lambda: email)
    monkeypatch.setattr(
        service,
        "_default_telegram_channel",
        MagicMock(side_effect=ValueError("private token")),
    )
    headers = {"Idempotency-Key": "one"}
    with TestClient(app) as client:
        res = client.post("/v1/reminders/run", headers=headers)
        assert res.status_code == 200
        assert "private token" not in res.text
        assert res.json()["status"] == "partial"
        assert res.json()["delivered_via"] == ["email", "web"]
    with TestClient(app) as client:
        again = client.post("/v1/reminders/run", headers=headers).json()
        assert again == {**res.json(), "reused": True}
        assert client.get("/v1/reminders/notifications").json()["count"] == 1
        assert (
            client.post(
                "/v1/reminders/run", headers=headers, json={"within_days": 3}
            ).status_code
            == 409
        )
    email.send.assert_called_once()


def test_unverified_delivery_requires_reconciliation(tmp_path):
    path = tmp_path / "items.db"
    send = MagicMock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        deliver_once(path, "attempt", {}, send)
    with pytest.raises(DeliveryConflict, match="unverified"):
        deliver_once(path, "attempt", {}, send)
    send.assert_called_once()


def test_web_failure_preserves_email_receipt(monkeypatch):
    monkeypatch.setattr(service, "_default_telegram_channel", lambda: None)
    web = MagicMock()
    web.push.side_effect = OSError("disk")
    report = service.deliver_reminder(
        service.ReminderDigest(subject="Lab", body="Due"),
        force=True,
        email_channel=MagicMock(),
        web_store=web,
    )
    assert report.delivered_via == ["email"] and "web" in report.failed_channels


def test_scheduler_does_not_replay_after_channel_started(tmp_path):
    path = str(tmp_path / "reminders.db")
    with ItemStore(path) as store:
        store.add_item("Lab", "task", due_date="2026-11-12")
    send = MagicMock(side_effect=TimeoutError)

    def scheduler():
        return DailyReminderScheduler(
            db_path=path, clock=lambda: datetime(2026, 11, 12, 9), deliver=send
        )

    with pytest.raises(TimeoutError):
        scheduler().check()
    scheduler().check()
    scheduler().check()
    send.assert_called_once()
