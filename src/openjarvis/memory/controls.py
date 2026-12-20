"""Local controls. An edit replaces the text, a correction preserves its history."""

import hashlib
import json
import time

from openjarvis.memory.capture import safe_text
from openjarvis.memory.personal import digest
from openjarvis.memory.timeline import subject_for

DEPENDENCIES = """
CREATE TABLE IF NOT EXISTS dependencies(
    memory TEXT REFERENCES memories(id) ON DELETE CASCADE, operation TEXT, expires REAL,
    PRIMARY KEY(memory,operation)
);
CREATE INDEX IF NOT EXISTS dependency_expiry ON dependencies(expires);
"""


def record_use(memory, rows, scope, request_id, conversation_id):
    """Link eligible evidence to checkpoints without keeping messages."""
    if not rows:
        return False
    with memory.connect(write=True) as db:
        settings = memory.options(db)
        if not settings["cloud"] or not settings["recall"]:
            return False
        for row in rows:
            if not db.execute(
                """SELECT 1 FROM memories WHERE id=? AND scope=?
                    AND confirmed AND shared
                    AND fingerprint=? AND valid_until IS ?""",
                (row["id"], memory.key(scope), row["fingerprint"], row["valid_until"]),
            ).fetchone():
                return False
        if request_id:
            payload = (
                json.dumps([conversation_id, request_id], ensure_ascii=False)
                if conversation_id
                else request_id
            )
            operation = hashlib.sha256(payload.encode()).hexdigest()
            db.execute("DELETE FROM dependencies WHERE expires<=?", (time.time(),))
            db.executemany(
                "INSERT OR REPLACE INTO dependencies VALUES (?,?,?)",
                [(r["id"], operation, time.time() + 86400) for r in rows],
            )
        return True


def invalidate(db, memory, ids):
    """Forget derived research but keep write identities for safe retries."""
    operations = {
        r[0]
        for ident in ids
        for r in db.execute(
            "SELECT operation FROM dependencies WHERE memory=?", (ident,)
        )
    }
    if operations and memory.items_path.is_file():
        db.execute("ATTACH DATABASE ? AS journal", (str(memory.items_path),))
        for table in (
            "chat_research_checkpoints",
            "chat_research_arguments",
            "chat_failed_research",
        ):
            db.executemany(
                f"DELETE FROM journal.{table} WHERE request_scope=?",
                [(op,) for op in operations],
            )
    db.executemany(
        "DELETE FROM dependencies WHERE memory=?", [(ident,) for ident in ids]
    )


def change(memory, scope, ident, action, text=None):
    key = memory.key(scope)
    with memory.connect(write=True) as db:
        row = db.execute(
            "SELECT * FROM memories WHERE scope=? AND id=?", (key, ident)
        ).fetchone()
        if not row:
            raise ValueError("Memory not found in this scope")
        if action == "forget":
            versions = db.execute(
                """WITH RECURSIVE versions(id) AS (
                SELECT ? UNION SELECT m.id FROM memories m
                    JOIN versions v ON m.supersedes=v.id
                UNION SELECT m.supersedes FROM memories m JOIN versions v ON m.id=v.id
                WHERE m.supersedes IS NOT NULL)
                SELECT id,fingerprint FROM memories WHERE scope=? AND id IN versions""",
                (ident, key),
            ).fetchall()
            invalidate(db, memory, [r["id"] for r in versions])
            for item in versions:
                db.execute(
                    "INSERT OR IGNORE INTO blocked VALUES (?,?)",
                    (key, item["fingerprint"]),
                )
                db.execute("DELETE FROM memories WHERE id=?", (item["id"],))
            return
        if action in ("edit", "exclude", "private"):
            invalidate(db, memory, [ident])
        if action == "edit":
            if not text or not text.strip() or len(text) > 4000:
                raise ValueError("Enter up to 4000 characters")
            fp = digest(text)
            if fp != row["fingerprint"]:
                if db.execute(
                    "SELECT 1 FROM blocked WHERE scope=? AND fingerprint=?", (key, fp)
                ).fetchone():
                    raise ValueError("That text was forgotten")
                db.execute(
                    "INSERT OR IGNORE INTO blocked VALUES (?,?)",
                    (key, row["fingerprint"]),
                )
            db.execute(
                """UPDATE memories SET text=?, fingerprint=?,
                    confirmed=1,confidence=1,shared=0,
                origin='user',expires=NULL,subject=? WHERE id=?""",
                (text.strip(), fp, subject_for(text), ident),
            )
            db.execute("DELETE FROM links WHERE memory=?", (ident,))
        elif action == "exclude":
            db.execute(
                "UPDATE memories SET confirmed=0,shared=0,expires=NULL WHERE id=?",
                (ident,),
            )
            db.execute("DELETE FROM links WHERE memory=?", (ident,))
        elif action == "confirm":
            db.execute(
                "UPDATE memories SET confirmed=1,confidence=1,expires=NULL WHERE id=?",
                (ident,),
            )
        elif action in ("share", "private"):
            if action == "share" and (
                not row["confirmed"] or not safe_text(row["text"])
            ):
                raise ValueError(
                    "Confirm and remove sensitive or unsafe content before sharing"
                )
            db.execute(
                "UPDATE memories SET shared=? WHERE id=?", (action == "share", ident)
            )
        else:
            raise ValueError("Unknown action")
