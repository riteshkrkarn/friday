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


def _deadlines(db, today, horizon):
    """Use the due-date index in both directions, fetching no item notes."""
    through = today + timedelta(days=horizon)
    query = """SELECT id,title,due_date FROM items
               WHERE status IN ('open','in_progress') AND due_date """
    for condition, params in (
        (
            "BETWEEN ? AND ? ORDER BY due_date,id",
            (today.isoformat(), through.isoformat()),
        ),
        ("< ? ORDER BY due_date DESC,id", (today.isoformat(),)),
    ):
        for source, title, due in db.execute(query + condition, params):
            label = "Overdue since" if due < today.isoformat() else "Due"
            yield Suggestion(
                "deadline",
                source,
                title,
                f"{label} {due}. This item is still active.",
                _identity("deadline", source, due),
            )


def _portfolio(db):
    for source, title, revision in db.execute("""
        SELECT id,title,updated_at FROM items
        WHERE status='done' AND item_type!='task' AND needs_update=1
        ORDER BY updated_at DESC,id"""):
        yield Suggestion(
            "portfolio",
            source,
            title,
            "Finished, with a resume or portfolio update still pending.",
            _identity("portfolio", source, revision),
        )


def _proposals(rules, now):
    for rule in rules.list_rules(status="proposed"):
        if not rule.supports_reminder() or rule.confirmed:
            continue
        created = datetime.fromisoformat(rule.created_at).astimezone()
        if now.astimezone() - created >= timedelta(days=30):
            continue
        reason = (
            "morning brief requests"
            if rule.supports_brief_reminder()
            else rule.action_key.removeprefix("item:create:") + " saves"
        )
        yield Suggestion(
            "routine",
            rule.id,
            rule.proposal_text,
            f"Based on {rule.count} {reason}. Approval required.",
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
    queues = []
    if settings.deadlines:
        queues.append(_deadlines(db, now.date(), settings.horizon_days))
    if settings.portfolio:
        queues.append(_portfolio(db))
    if settings.routines:
        queues.append(_proposals(rules, now))
    # Take one eligible signal per category before filling spare slots.
    result = []
    while queues and len(result) < 3:
        queue = queues.pop(0)
        for candidate in queue:
            hidden = db.execute(
                """SELECT 1 FROM assistance_feedback
                    WHERE id=? AND (until_day IS NULL OR until_day>?)""",
                (candidate.id, now.date().isoformat()),
            ).fetchone()
            if not hidden:
                result.append(candidate)
                queues.append(queue)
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
