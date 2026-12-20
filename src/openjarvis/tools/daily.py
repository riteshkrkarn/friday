"""Read the same local reports, preferences and notifications as Today."""

from datetime import date

DAILY_ACTIONS = {
    "morning_brief": "Morning brief",
    "reminder_preview": "Reminder preview",
    "notifications": "Unread reminders",
    "routine_suggestions": "Routine suggestions",
}


def daily_report(store, action, arguments):
    from openjarvis.learning.repetition import RepetitionStore
    from openjarvis.reminders.service import WebNotificationStore, build_reminder_digest
    from openjarvis.reports.morning_brief import (
        BriefPreferencesStore,
        generate_morning_brief,
    )

    day = (
        date.fromisoformat(arguments["date"]) if arguments.get("date") else date.today()
    )
    if action == "morning_brief":
        with BriefPreferencesStore(store._db_path) as prefs:
            brief = generate_morning_brief(store, prefs, today=day)
        text = brief.text
        if not any(brief.sections.values()):
            text = "No matching items in your selected brief sections."
    elif action == "reminder_preview":
        days = int(arguments.get("within_days", 2))
        if not 0 <= days <= 365:
            raise ValueError("Preview range must be between 0 and 365 days")
        digest = build_reminder_digest(store, today=day, within_days=days)
        text = "Preview only. Nothing was sent or scheduled.\n\n" + digest.body
    elif action == "notifications":
        with WebNotificationStore(store._db_path) as web:
            entries = web.list_notifications(unread_only=True, limit=11)
        text = "\n\n".join(f"{r['subject']}\n{r['body']}" for r in entries[:10])
        if len(entries) > 10:
            text += "\n\nMore unread reminders in Today."
        text = text or "No unread reminder notifications."
    elif action == "routine_suggestions":
        with RepetitionStore(store._db_path) as rules:
            pending = rules.list_rules(status="proposed")
        text = "\n".join(f"- {r.proposal_text}" for r in pending[:10])
        if pending:
            text += "\n\nReview pending suggestions in Today. No rule was activated."
        else:
            text = "No pending routine suggestions."
    else:
        raise ValueError("Unknown report")
    if len(text) > 4000:
        text = text[:4000] + "\n\nShowing an excerpt. Check Today for details."
    return {"report": action, "text": text, "date": day.isoformat()}
