from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from openjarvis.learning.repetition import RepetitionStore, track_chat_request
from openjarvis.reminders.scheduler import DailyReminderScheduler


def proposed(path):
    for _ in range(3):
        track_chat_request("show my morning brief", db_path=path)
    with RepetitionStore(path) as db:
        return db.list_rules()[0]


def test_approved_weekly_reminder_runs_at_edited_time_only(tmp_path):
    path = str(tmp_path / "data.db")
    rule = proposed(path)
    with RepetitionStore(path) as db:
        for bad in ("*/5 * * * *", "0 25 * * *", "60 8 * * 2", "0 8 * * 1-3", ""):
            with pytest.raises(ValueError):
                db.decide_rule(rule.id, "change", updated_schedule=bad)
        assert not db.get_rule(rule.id).confirmed
        changed = db.decide_rule(
            rule.id, "change", updated_schedule="15 7 * * 1", version=rule.created_at
        )
        assert changed.confirmed and changed.supports_brief_reminder()
        assert "Monday at 07:15" in changed.proposal_text
        assert (
            db.decide_rule(
                rule.id,
                "change",
                updated_schedule="15 7 * * 1",
                version=rule.created_at,
            )
            == changed
        )
    now = [datetime(2035, 1, 7, 10, tzinfo=timezone.utc)]
    send = Mock()
    job = DailyReminderScheduler(db_path=path, clock=lambda: now[0], deliver=send)
    assert now[0].weekday() == 6
    assert job.check_accepted_rules() == 0
    now[0] = now[0].replace(day=8, hour=7, minute=14)
    assert job.check_accepted_rules() == 0
    now[0] = now[0].replace(minute=15)
    assert job.check_accepted_rules() == 1
    assert "weekly" in send.call_args.args[0].body
    assert job.check_accepted_rules() == 0
    with RepetitionStore(path) as db:
        db.decide_rule(rule.id, "reject")
    now[0] = now[0].replace(day=15)
    assert job.check_accepted_rules() == 0


def test_old_mismatched_schedule_is_inert(tmp_path):
    path = str(tmp_path / "data.db")
    rule = proposed(path)
    rule.suggested_schedule = "0 10 * * *"
    assert not rule.supports_reminder()


def test_pause_quiet_hours_and_last_second_rejection(tmp_path, monkeypatch):
    from openjarvis.learning.assistance import update_preferences

    path = str(tmp_path / "data.db")
    rule = proposed(path)
    with RepetitionStore(path) as db:
        db.decide_rule(rule.id, "accept")
        update_preferences(db._conn, 0, quiet_start="22:00", quiet_end="10:00")
    now = [datetime(2035, 1, 8, 9, tzinfo=timezone.utc)]
    send, run = Mock(), Mock()
    job = DailyReminderScheduler(
        db_path=path, clock=lambda: now[0], deliver=send, run=run
    )
    assert not job.check() and not job.check_accepted_rules()
    now[0] = now[0].replace(hour=10)
    with RepetitionStore(path) as db:
        update_preferences(db._conn, 1, pause_reminders=True)
    assert not job.check() and not job.check_accepted_rules()
    with RepetitionStore(path) as db:
        update_preferences(db._conn, 2, pause_reminders=False, learning=False)
    assert job.check()
    run.assert_called_once()
    original = job._claim

    def withdraw(*args):
        owner = original(*args)
        with RepetitionStore(path) as db:
            db.decide_rule(rule.id, "reject")
        return owner

    monkeypatch.setattr(job, "_claim", withdraw)
    assert job.check_accepted_rules() == 0
    send.assert_not_called()
