from datetime import datetime
from unittest.mock import Mock

import pytest

from openjarvis.learning.repetition import RepetitionStore
from openjarvis.reminders.delivery import scheduled_activity
from openjarvis.reminders.scheduler import DailyReminderScheduler
from openjarvis.reminders.service import DeliveryReport
from openjarvis.tools.item_store import ItemStore


def test_history_reports_real_channels_not_scheduler_claims(tmp_path):
    path = str(tmp_path / "items.db")
    with ItemStore(path) as store:
        store.add_item("Private report", "task", due_date="2026-12-12")
    now = [datetime(2026, 12, 12, 10)]
    send = Mock(
        side_effect=[
            TimeoutError(),
            DeliveryReport(delivered_via=["web"], failed_channels={"email": "secret"}),
            DeliveryReport(skipped=True),
            DeliveryReport(delivered_via=["email"]),
        ]
    )

    def tick():
        return DailyReminderScheduler(
            db_path=path, clock=lambda: now[0], deliver=send
        ).check()

    with pytest.raises(TimeoutError):
        tick()
    tick()
    for day in (13, 14, 15):
        now[0] = now[0].replace(day=day)
        assert tick()
    with RepetitionStore(path) as db:
        rows = scheduled_activity(db._conn)
        assert [r["status"] for r in rows] == [
            "delivered",
            "skipped",
            "partial",
            "unconfirmed",
        ]
        assert rows[2]["delivered_via"] == ["web"]
        assert rows[2]["unconfirmed"] == ["email"]
        assert "secret" not in str(rows) and "Private report" not in str(rows)
    assert send.call_count == 4
