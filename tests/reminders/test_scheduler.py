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


def test_abandoned_claim_is_recovered_without_repeating_completed_run(tmp_path):
    now = [datetime(2026, 12, 12, 8, 0)]
    run = Mock()
    scheduler = DailyReminderScheduler(
        db_path=str(tmp_path / "items.db"), clock=lambda: now[0], run=run
    )
    old_owner = scheduler._claim("daily", "2026-12-12", now[0])
    assert old_owner is not None
    now[0] = datetime(2026, 12, 12, 8, 9)
    assert scheduler.check() is False
    now[0] = datetime(2026, 12, 12, 8, 11)
    assert scheduler.check() is True
    scheduler._finish_claim("daily", "2026-12-12", old_owner, success=False)
    assert scheduler.check() is False
    run.assert_called_once()


def test_existing_completed_reminder_is_not_repeated_after_upgrade(tmp_path):
    import sqlite3

    path = str(tmp_path / "items.db")
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE reminder_runs (day TEXT PRIMARY KEY)")
        conn.execute("INSERT INTO reminder_runs VALUES ('2026-12-12')")
    run = Mock()
    scheduler = DailyReminderScheduler(
        db_path=path, clock=lambda: datetime(2026, 12, 12, 12), run=run
    )
    assert scheduler.check() is False
    run.assert_not_called()


def test_accepted_item_reminder_runs_once_and_can_be_stopped(tmp_path):
    from datetime import timezone

    from openjarvis.learning.repetition import RepetitionStore
    from openjarvis.tools.item_store import ItemStore

    path = str(tmp_path / "items.db")
    with ItemStore(path) as items:
        for title in ("One", "Two", "Three"):
            items.add_item(title, "project")
    deliver = Mock()
    now = [datetime(2026, 12, 12, 9, tzinfo=timezone.utc)]
    scheduler = DailyReminderScheduler(
        db_path=path, clock=lambda: now[0], deliver=deliver
    )

    assert scheduler.check_accepted_rules() == 0
    with RepetitionStore(path) as store:
        rule = store.list_rules(status="proposed")[0]
        assert rule.supports_item_reminder()
        store.decide_rule(rule.id, "accept")
        store._conn.execute(
            "UPDATE learned_rules SET decided_at = ? WHERE id = ?",
            ("2026-12-12T08:00:00+00:00", rule.id),
        )
        store._conn.commit()
    assert scheduler.check_accepted_rules() == 1
    assert scheduler.check_accepted_rules() == 0
    assert "project" in deliver.call_args.args[0].body
    with RepetitionStore(path) as store:
        store.decide_rule(rule.id, "reject")
    now[0] = datetime(2026, 12, 13, 9, tzinfo=timezone.utc)
    assert scheduler.check_accepted_rules() == 0
    assert deliver.call_count == 1


def test_rule_accepted_after_due_time_waits_until_next_day(tmp_path):
    from datetime import timezone

    from openjarvis.learning.repetition import RepetitionStore
    from openjarvis.tools.item_store import ItemStore

    path = str(tmp_path / "items.db")
    with ItemStore(path) as items:
        for title in ("One", "Two", "Three"):
            items.add_item(title, "task")
    with RepetitionStore(path) as store:
        rule = store.list_rules(status="proposed")[0]
        store.decide_rule(rule.id, "accept")
        store._conn.execute(
            "UPDATE learned_rules SET decided_at = ? WHERE id = ?",
            ("2026-12-12T10:00:00+00:00", rule.id),
        )
        store._conn.commit()
    now = [datetime(2026, 12, 12, 10, tzinfo=timezone.utc)]
    scheduler = DailyReminderScheduler(
        db_path=path, clock=lambda: now[0], deliver=Mock()
    )
    assert scheduler.check_accepted_rules() == 0
    now[0] = datetime(2026, 12, 13, 9, tzinfo=timezone.utc)
    assert scheduler.check_accepted_rules() == 1


def test_accepted_morning_brief_rule_runs_only_after_confirmation(tmp_path):
    from datetime import timezone

    from openjarvis.learning.repetition import RepetitionStore, track_chat_request

    path = str(tmp_path / "items.db")
    for _ in range(3):
        track_chat_request("Show my morning brief", db_path=path)
    now = datetime(2026, 12, 12, 9, tzinfo=timezone.utc)
    deliver = Mock()
    scheduler = DailyReminderScheduler(db_path=path, clock=lambda: now, deliver=deliver)
    assert scheduler.check_accepted_rules() == 0
    with RepetitionStore(path) as store:
        rule = store.list_rules(status="proposed")[0]
        store.decide_rule(rule.id, "accept")
        store._conn.execute(
            "UPDATE learned_rules SET decided_at = ? WHERE id = ?",
            ("2026-12-12T08:00:00+00:00", rule.id),
        )
        store._conn.commit()
    assert scheduler.check_accepted_rules() == 1
    assert scheduler.check_accepted_rules() == 0
    assert "morning brief" in deliver.call_args.args[0].body


def test_changed_rule_does_not_run_as_a_different_reminder(tmp_path):
    from datetime import timezone

    from openjarvis.learning.repetition import RepetitionStore
    from openjarvis.tools.item_store import ItemStore

    path = str(tmp_path / "items.db")
    with ItemStore(path) as items:
        for title in ("One", "Two", "Three"):
            items.add_item(title, "task")
    with RepetitionStore(path) as store:
        rule = store.list_rules(status="proposed")[0]
        changed = store.decide_rule(rule.id, "change", updated_prompt="Something else")
        assert changed is not None and not changed.supports_item_reminder()
    deliver = Mock()
    scheduler = DailyReminderScheduler(
        db_path=path,
        clock=lambda: datetime(2030, 1, 1, 12, tzinfo=timezone.utc),
        deliver=deliver,
    )
    assert scheduler.check_accepted_rules() == 0
    deliver.assert_not_called()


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
