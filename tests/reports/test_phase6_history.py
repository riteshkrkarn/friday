from datetime import date

from openjarvis.reminders.service import build_reminder_digest
from openjarvis.reports.morning_brief import (
    BriefPreferencesStore,
    generate_morning_brief,
)
from openjarvis.tools.item_store import ItemStore


def test_done_history_never_displaces_active_deadlines(tmp_path):
    path = str(tmp_path / "items.db")
    day = date(2026, 11, 26)
    with ItemStore(path) as items, BriefPreferencesStore(path) as prefs:
        with items._conn:
            items._conn.executemany(
                """INSERT INTO items(
                       id,title,item_type,due_date,status,created_at,updated_at)
                   VALUES (?,'Old lab','task','2026-11-01','done','then','then')""",
                [(str(i),) for i in range(550)],
            )
        live = items.add_item(
            "Final lab", "task", due_date="2026-11-25", status="in_progress"
        )
        brief = generate_morning_brief(items, prefs, today=day)
        assert [i.id for i in brief.sections["open_tasks"]] == [live.id]
        assert [i.id for i in brief.sections["deadlines_today"]] == [live.id]
        digest = build_reminder_digest(items, today=day)
        assert [i.id for i in digest.overdue] == [live.id]
        prefs.exclude_section("open_tasks")
        prefs.exclude_section("deadlines_today")
        hidden = generate_morning_brief(items, prefs, today=day)
        assert "selected brief sections" in hidden.text
