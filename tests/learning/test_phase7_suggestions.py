from datetime import datetime, timedelta

import pytest

from openjarvis.learning.assistance import PreferenceConflict, update_preferences
from openjarvis.learning.repetition import RepetitionStore
from openjarvis.learning.suggestions import respond, suggestions
from openjarvis.tools.item_store import ItemStore


def test_live_sources_and_persistent_feedback(tmp_path):
    path = str(tmp_path / "db")
    now = datetime.now()
    today = now.date().isoformat()
    later = (now.date() + timedelta(days=1)).isoformat()
    with ItemStore(path) as items, RepetitionStore(path) as rules:
        due = items.add_item("Exam", "task", due_date=today)
        items.add_item("Internship", "project", status="done", needs_update=True)
        for title in ("A", "B", "C"):
            items.add_item(title, "hackathon")
        cards = suggestions(items, rules, now)
        assert [c.kind for c in cards] == ["deadline", "portfolio", "routine"]
        assert cards[0].source_id == due.id
        for c in cards:
            assert c.reason
        assert respond(items, rules, now, cards[0].id, "snooze", today) == later
        assert respond(items, rules, now, cards[0].id, "snooze", today) == later
        respond(items, rules, now, cards[1].id, "dismiss", today)
        respond(items, rules, now, cards[2].id, "dismiss", today)
        assert not rules.list_rules()[0].confirmed
    with ItemStore(path) as items, RepetitionStore(path) as rules:
        assert not suggestions(items, rules, now)
        tomorrow = now + timedelta(days=1)
        with pytest.raises(PreferenceConflict):
            respond(items, rules, tomorrow, cards[0].id, "snooze", today)
        (late,) = suggestions(items, rules, tomorrow)
        assert "Overdue" in late.reason
        respond(items, rules, tomorrow, late.id, "dismiss", later)
        items.update_item(due.id, due_date=later)
        assert suggestions(items, rules, tomorrow)[0].id != late.id
        items.update_item(due.id, status="done")
        assert not suggestions(items, rules, tomorrow)


def test_rank_limit_stale_source_and_controls(tmp_path):
    path = str(tmp_path / "db")
    now = datetime(2026, 12, 12, 11)
    with ItemStore(path) as items, RepetitionStore(path) as rules:
        for day in (11, 13, 12, 10, 22):
            items.add_item(str(day), "task", due_date=f"2026-12-{day}")
        items.add_item("Past", "task", due_date="2026-11-12", status="done")
        update_preferences(items._conn, 0, routines=False)
        cards = suggestions(items, rules, now)
        assert [c.title for c in cards] == ["12", "13", "11"]
        items.delete_item(cards[0].source_id)
        with pytest.raises(PreferenceConflict):
            respond(items, rules, now, cards[0].id, "dismiss", "2026-12-12")
        update_preferences(items._conn, 1, horizon_days=0)
        assert [c.title for c in suggestions(items, rules, now)] == ["11", "10"]
        update_preferences(items._conn, 2, quiet_start="11:00", quiet_end="12:00")
        assert not suggestions(items, rules, now)
        update_preferences(items._conn, 3, deadlines=False)
        assert not suggestions(items, rules, now.replace(hour=13))


def test_long_backlog_does_not_hide_deadline_or_other_sources(tmp_path):
    path = str(tmp_path / "items.db")
    now = datetime.now()
    with ItemStore(path) as items, RepetitionStore(path) as rules:
        for title in ("a", "b", "c"):
            items.add_item(title, "task", due_date="2020-01-01")
        items.add_item("Exam", "task", due_date=now.date().isoformat())
        items.add_item("Demo", "project", status="done", needs_update=True)
        with items._conn:
            items._conn.executemany(
                """INSERT INTO items(id,title,item_type,due_date,status,
                          created_at,updated_at)
                   VALUES (?,'Old','task','2020-02-01','open','then','then')""",
                [(str(i),) for i in range(1500)],
            )
        cards = suggestions(items, rules, now)
        assert [c.kind for c in cards] == ["deadline", "portfolio", "routine"]
        assert cards[0].title == "Exam" and cards[1].title == "Demo"
        assert "3 task saves" in cards[2].reason
