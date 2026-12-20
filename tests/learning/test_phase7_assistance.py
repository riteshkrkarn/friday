import sqlite3
from datetime import datetime

import pytest

from openjarvis.learning.assistance import (
    Assistance,
    PreferenceConflict,
    preferences,
    update_preferences,
)
from openjarvis.learning.repetition import RepetitionStore, track_chat_request


def test_learning_pause_survives_restart_and_keeps_decisions(tmp_path):
    path = str(tmp_path / "data.db")
    for _ in range(3):
        track_chat_request("morning brief", db_path=path)
    with RepetitionStore(path) as store:
        rule = store.list_rules()[0]
        store.decide_rule(rule.id, "reject")
        update_preferences(store._conn, 0, learning=False)
    with RepetitionStore(path) as store:
        assert not preferences(store._conn).learning
        for i in range(4):
            store.record_event("log", "log", operation=i)
        assert not store._conn.execute("SELECT 1 FROM counted_requests").fetchone()
        assert not store._conn.execute(
            "SELECT 1 FROM repetition_events WHERE action_key='log'"
        ).fetchone()
        with pytest.raises(PreferenceConflict):
            update_preferences(store._conn, 0, learning=True)
        update_preferences(store._conn, 1, learning=True)
        for i in range(3):
            store.record_event("log", "log", operation=i)
        assert store.get_rule(rule.id).status == "rejected"
        assert len(store.list_rules()) == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"quiet_start": "12:30"},
        {"quiet_end": "25:00", "quiet_start": "22:00"},
        {"unknown": 0},
        {"learning": 1},
        {"horizon_days": True},
        {"horizon_days": 15},
    ],
)
def test_invalid_preferences_are_atomic(bad):
    db = sqlite3.connect(":memory:")
    with pytest.raises(ValueError):
        update_preferences(db, 0, **bad)
    assert preferences(db) == Assistance()
    db.close()


def test_quiet_hour_boundaries():
    for start, end, inside, outside in [
        ("22:00", "07:30", 0, 12),
        ("10:00", "14:00", 12, 23),
    ]:
        pref = Assistance(quiet_start=start, quiet_end=end)
        assert pref.quiet(datetime(2026, 1, 1, inside))
        assert not pref.quiet(datetime(2026, 1, 1, outside))
        assert pref.quiet(datetime.fromisoformat("2026-01-01T" + start))
        assert not pref.quiet(datetime.fromisoformat("2026-01-01T" + end))
