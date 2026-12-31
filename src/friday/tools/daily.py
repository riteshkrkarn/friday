"""Read the same local reports, preferences and notifications as Friday's UI."""

from datetime import date, datetime

DAILY_ACTIONS = {
    "hackathon_matches": "Hackathon matches",
    "possible_hackathons": "Possible hackathon matches",
    "new_hackathon_matches": "Latest hackathon alert",
    "morning_brief": "Morning brief",
    "reminder_preview": "Reminder preview",
    "notifications": "Unread reminders",
    "suggestions": "Suggestions for today",
    "reminder_activity": "Scheduled reminder activity",
    "routine_suggestions": "Routine suggestions",
}


def daily_report(store, action, arguments):
    from friday.learning.repetition import RepetitionStore
    from friday.reminders.service import WebNotificationStore, build_reminder_digest
    from friday.reports.morning_brief import (
        BriefPreferencesStore,
        generate_morning_brief,
    )

    day = (
        date.fromisoformat(arguments["date"]) if arguments.get("date") else date.today()
    )
    if action in {"hackathon_matches", "possible_hackathons", "new_hackathon_matches"}:
        from friday.hackathons.reports import match_report

        text = match_report(store._db_path, action)
    elif action == "morning_brief":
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
    elif action == "suggestions":
        from friday.learning.assistance import preferences
        from friday.learning.suggestions import suggestions

        now = datetime.now().astimezone()
        prefs = preferences(store._conn)
        if not prefs.suggestions:
            text = "Suggestions are turned off in Today."
        elif prefs.quiet(now):
            text = "Suggestions are paused during quiet hours."
        else:
            with RepetitionStore(store._db_path) as rules:
                cards = suggestions(store, rules, now)
            text = "\n".join(f"- {c.title} — {c.reason}" for c in cards)
            if text:
                text += "\n\nReview in Today. No items or schedules were changed."
            else:
                text = "No current suggestions match your preferences."
    elif action == "reminder_activity":
        from friday.reminders.delivery import scheduled_activity

        lines = []
        for entry in scheduled_activity(store._conn):
            name = "Routine" if entry["rule_id"] else "Daily digest"
            line = f"- {entry['day']} · {name} · {entry['status']}"
            if entry["delivered_via"]:
                line += " · confirmed via " + ", ".join(entry["delivered_via"])
            if entry["unconfirmed"]:
                line += " · unconfirmed via " + ", ".join(entry["unconfirmed"])
            lines.append(line)
        text = "\n".join(lines) or "No scheduled attempts recorded."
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
