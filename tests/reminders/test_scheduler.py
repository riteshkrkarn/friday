"""Integration boundaries for Friday's daily reminder scheduler."""

from datetime import datetime
from unittest.mock import Mock

import pytest

from openjarvis.reminders.scheduler import DailyReminderScheduler


def test_scheduler_runs_after_local_time_once_across_restarts(tmp_path):
    now = [datetime(2026, 12, 12, 7, 59)]
    run = Mock()
    kwargs = {
        "db_path": str(tmp_path / "items.db"),
        "clock": lambda: now[0],
        "run": run,
    }
    scheduler = DailyReminderScheduler(**kwargs)
    assert scheduler.check() is False
    now[0] = datetime(2026, 12, 12, 8, 0)
    assert scheduler.check() is True
    assert scheduler.check() is False
    assert DailyReminderScheduler(**kwargs).check() is False
    run.assert_called_once_with(within_days=2, today=now[0].date())
    now[0] = datetime(2026, 12, 13, 12, 0)
    assert scheduler.check() is True
    assert run.call_count == 2


def test_failed_check_is_retried(tmp_path):
    run = Mock(side_effect=[RuntimeError("temporary error"), None])
    scheduler = DailyReminderScheduler(
        db_path=str(tmp_path / "items.db"),
        clock=lambda: datetime(2026, 12, 12, 9),
        run=run,
    )
    with pytest.raises(RuntimeError, match="temporary error"):
        scheduler.check()
    assert scheduler.check() is True
    assert run.call_count == 2


def test_app_starts_and_stops_reminder_scheduler(monkeypatch):
    from fastapi.testclient import TestClient

    from openjarvis.core.config import JarvisConfig
    from openjarvis.server.app import create_app

    instance = Mock()
    scheduler_class = Mock(return_value=instance)
    monkeypatch.setattr(
        "openjarvis.reminders.scheduler.DailyReminderScheduler", scheduler_class
    )
    config = JarvisConfig()
    config.capture.enabled = False
    config.security.enabled = False
    config.traces.enabled = False
    config.analytics.enabled = False
    app = create_app(Mock(), "test", config=config)
    with TestClient(app):
        instance.start.assert_called_once()
        assert app.state.friday_reminder_scheduler is instance
    instance.stop.assert_called_once()
