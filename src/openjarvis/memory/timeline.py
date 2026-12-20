"""Versioned corrections and explicit point-in-time recall."""

import re
import time
from datetime import date, datetime, timezone
from datetime import time as day_time

from openjarvis.memory.personal import digest


def upgrade(db):
    if "valid_from" not in {
        c["name"] for c in db.execute("PRAGMA table_info(memories)")
    }:
        db.execute("ALTER TABLE memories ADD COLUMN valid_from REAL")
        db.execute("ALTER TABLE memories ADD COLUMN valid_until REAL")
        db.execute("ALTER TABLE memories ADD COLUMN supersedes TEXT")
        db.execute("ALTER TABLE memories ADD COLUMN subject TEXT")
        db.execute("UPDATE memories SET valid_from=occurred")
    db.execute(
        "CREATE INDEX IF NOT EXISTS subject_history "
        "ON memories(scope,subject,valid_until)"
    )


def subject_for(text):
    match = re.fullmatch(r"my ([\w -]{1,70}) is .+", " ".join(text.lower().split()))
    return match[1] if match else None


def as_of_query(text):
    match = re.search(r"\bas of (\d{4}-\d\d-\d\d)\b", text, re.I)
    if match:
        return datetime.combine(
            date.fromisoformat(match[1]), day_time.max, timezone.utc
        ).timestamp()
    return None


def window(at=None):
    at = time.time() if at is None else at
    return " AND m.valid_from<=? AND (m.valid_until IS NULL OR m.valid_until>?)", (
        at,
        at,
    )


def correct(memory, ident, text, *, scope=None, effective=None):
    """Save a private correction and keep the old version for dated queries."""
    from openjarvis.memory.controls import invalidate

    at = time.time() if effective is None else effective
    with memory.connect(write=True) as db:
        row = db.execute(
            "SELECT * FROM memories WHERE scope=? AND id=? AND confirmed "
            "AND valid_until IS NULL",
            (memory.key(scope), ident),
        ).fetchone()
        if not row or not row["valid_from"] <= at <= time.time():
            raise ValueError("Select the current record and a valid correction date")
        if db.execute(
            "SELECT 1 FROM memories WHERE scope=? AND fingerprint=?",
            (row["scope"], digest(text)),
        ).fetchone():
            raise ValueError("That statement already exists")
        new = memory.insert(
            db,
            text,
            scope=scope,
            occurred=at,
            kind=row["kind"],
            importance=row["importance"],
            source="correction",
            subject=row["subject"],
        )
        if not new:
            raise ValueError("That statement was excluded")
        invalidate(db, memory, [ident])
        db.execute("UPDATE memories SET valid_until=? WHERE id=?", (at, ident))
        db.execute("UPDATE memories SET supersedes=? WHERE id=?", (ident, new))
        db.execute(
            """INSERT INTO links SELECT entity,?,relation FROM links WHERE memory=?""",
            (new, ident),
        )
        return new


def conflicts(memory, rows, *, scope=None, at=None, cloud=False):
    """Ask when two eligible versions of a single-valued subject overlap."""
    condition, params = window(at)
    with memory.connect() as db:
        for subject in {row.get("subject") for row in rows} - {None, ""}:
            hits = db.execute(
                f"""SELECT id FROM memories m WHERE scope=? AND subject=?
                AND confirmed AND (shared OR ?=0) {condition} LIMIT 2""",
                (memory.key(scope), subject, cloud, *params),
            ).fetchall()
            if len(hits) > 1:
                return True
    return False
