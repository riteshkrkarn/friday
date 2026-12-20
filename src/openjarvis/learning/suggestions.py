"""On-demand, read-only suggestions from current local records."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta

from openjarvis.learning.assistance import PreferenceConflict, preferences
from openjarvis.learning.repetition import RepetitionStore
from openjarvis.tools.item_store import ItemStore


@dataclass(frozen=True)
class Suggestion:
    kind: str
    source_id: str
    title: str
    reason: str
    id: str


def _identity(kind, source, signal):
    return hashlib.sha256(f"{kind}:{source}:{signal}".encode()).hexdigest()


def _candidates(items, rules, settings, now):
    today = now.date()
    if settings.deadlines:
        through = today + timedelta(days=settings.horizon_days)
        for item in items.report_items(through=through):
            label = "Overdue since" if item.due_date < today.isoformat() else "Due"
            yield Suggestion(
                "deadline",
                item.id,
                item.title,
                f"{label} {item.due_date}. This item is still active.",
                _identity("deadline", item.id, item.due_date),
            )
    if settings.portfolio:
        for item in items.pending_updates():
            if item.status == "done" and item.item_type != "task":
                yield Suggestion(
                    "portfolio",
                    item.id,
                    item.title,
                    "Finished, with a resume or portfolio update still pending.",
                    _identity("portfolio", item.id, item.updated_at),
                )
    if settings.routines:
        for rule in rules.list_rules(status="proposed"):
            if not rule.supports_reminder() or rule.confirmed:
                continue
            created = datetime.fromisoformat(rule.created_at).astimezone()
            if now.astimezone() - created >= timedelta(days=30):
                continue
            yield Suggestion(
                "routine",
                rule.id,
                rule.proposal_text,
                f"Based on {rule.count} requests or saves. Approval required.",
                _identity("routine", rule.id, rule.created_at),
            )


def _feedback_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS assistance_feedback(
        id TEXT PRIMARY KEY, decision TEXT NOT NULL, until_day TEXT)""")


def suggestions(
    items: ItemStore, rules: RepetitionStore, now: datetime
) -> list[Suggestion]:
    db = items._conn
    settings = preferences(db)
    if not settings.suggestions or settings.quiet(now):
        return []
    _feedback_table(db)
    result = []
    for candidate in _candidates(items, rules, settings, now):
        if db.execute(
            """SELECT 1 FROM assistance_feedback
                WHERE id=? AND (until_day IS NULL OR until_day>?)""",
            (candidate.id, now.date().isoformat()),
        ).fetchone():
            continue
        result.append(candidate)
        if len(result) == 3:
            break
    return result


def respond(
    items: ItemStore,
    rules: RepetitionStore,
    now: datetime,
    signal_id: str,
    decision: str,
    day: str,
):
    """Hide a signal without changing its source or approving a routine."""
    if day != now.date().isoformat():
        raise PreferenceConflict("Review today’s suggestions first")
    if decision not in ("dismiss", "snooze"):
        raise ValueError("Choose snooze or dismiss")
    db = items._conn
    with db:
        db.execute("BEGIN IMMEDIATE")
        _feedback_table(db)
        previous = db.execute(
            """SELECT decision,until_day FROM assistance_feedback
                             WHERE id=?""",
            (signal_id,),
        ).fetchone()
        if previous and (not previous[1] or previous[1] > now.date().isoformat()):
            if previous[0] == decision:
                return previous[1]
            raise PreferenceConflict("This suggestion has already been handled")
        if not any(s.id == signal_id for s in suggestions(items, rules, now)):
            raise PreferenceConflict("This suggestion is no longer current")
        until = (
            (now.date() + timedelta(days=1)).isoformat()
            if decision == "snooze"
            else None
        )
        db.execute(
            "INSERT OR REPLACE INTO assistance_feedback VALUES(?,?,?)",
            (signal_id, decision, until),
        )
        return until
