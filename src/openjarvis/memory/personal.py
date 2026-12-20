"""Local personal history. Each scope belongs to one server-selected profile."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Scope:
    owner: str
    project: str = ""
    conversation: str = ""

    @property
    def key(self) -> str:
        if not self.owner.strip():
            raise ValueError("A memory owner is required")
        return json.dumps(
            [self.owner, self.project, self.conversation], separators=(",", ":")
        )


def digest(text: str) -> str:
    return hashlib.sha256(" ".join(text.casefold().split()).encode()).hexdigest()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories(
    id TEXT PRIMARY KEY, scope TEXT NOT NULL, text TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
    kind TEXT NOT NULL, origin TEXT NOT NULL, confirmed INTEGER NOT NULL,
        shared INTEGER NOT NULL,
    confidence REAL NOT NULL, importance REAL NOT NULL,
        learned REAL NOT NULL, occurred REAL NOT NULL,
    expires REAL, UNIQUE(scope, fingerprint)
);
CREATE INDEX IF NOT EXISTS recent_memory ON memories(scope, occurred DESC);
CREATE INDEX IF NOT EXISTS pending_expiry ON memories(expires)
    WHERE expires IS NOT NULL;
CREATE TABLE IF NOT EXISTS sources(
    memory_id TEXT REFERENCES memories(id) ON DELETE CASCADE,
        source TEXT, conversation TEXT,
    PRIMARY KEY(memory_id, source, conversation)
);
CREATE TABLE IF NOT EXISTS blocked(scope TEXT, fingerprint TEXT,
    PRIMARY KEY(scope, fingerprint));
CREATE TABLE IF NOT EXISTS settings(scope TEXT, name TEXT, value TEXT,
    PRIMARY KEY(scope,name));
"""


class PersonalMemory:
    """Use separate short transactions for capture workers and readers."""

    def __init__(self, path: str | Path, owner: str = "local"):
        from openjarvis.memory.controls import DEPENDENCIES
        from openjarvis.memory.relationships import SCHEMA as GRAPH
        from openjarvis.memory.search import INDEX, CloudVectors
        from openjarvis.memory.summaries import SCHEMA as SUMMARIES
        from openjarvis.memory.timeline import upgrade

        self.embedder = CloudVectors()
        self.path = Path(path)
        self.items_path = self.path.with_name("items.db")
        self.scope = Scope(owner)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(_SCHEMA)
            db.executescript(INDEX)
            db.executescript(GRAPH)
            db.executescript(DEPENDENCIES)
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                db.execute("INSERT INTO personal_fts(personal_fts) VALUES ('rebuild')")
                db.execute("PRAGMA user_version=1")
            upgrade(db)
            db.executescript(SUMMARIES)
            db.execute("DELETE FROM memories WHERE expires <= ?", (time.time(),))

    @contextmanager
    def connect(self, *, write=False):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def key(self, scope: Scope | None) -> str:
        scope = scope or self.scope
        if scope.owner != self.scope.owner:
            raise ValueError("Memory belongs to another profile")
        return scope.key

    def options(self, db=None):
        if db is None:
            with self.connect() as conn:
                return self.options(conn)
        values = dict(
            db.execute(
                "SELECT name,value FROM settings WHERE scope=?", (self.scope.key,)
            )
        )
        return {
            name: values.get(name) == "1"
            for name in ("capture", "recall", "cloud", "embeddings")
        }

    def configure(self, **options):
        from openjarvis.memory.controls import invalidate

        with self.connect(write=True) as db:
            current = self.options(db)
            for name, value in options.items():
                if name not in current or type(value) is not bool:
                    raise ValueError("Invalid memory setting")
                db.execute(
                    "INSERT OR REPLACE INTO settings VALUES (?,?,?)",
                    (self.scope.key, name, str(int(value))),
                )
            if any(options.get(k) is False for k in ("cloud", "embeddings", "recall")):
                owner = self.scope.owner
                db.execute(
                    """DELETE FROM vectors WHERE id IN
                    (SELECT id FROM memories WHERE json_extract(scope,'$[0]')=?)""",
                    (owner,),
                )
                db.execute(
                    "DELETE FROM rollups WHERE cloud=1 "
                    "AND json_extract(scope,'$[0]')=?",
                    (owner,),
                )
                ids = [
                    r[0]
                    for r in db.execute(
                        """SELECT DISTINCT memory FROM dependencies
                    JOIN memories ON id=memory WHERE json_extract(scope,'$[0]')=?""",
                        (owner,),
                    )
                ]
                invalidate(db, self, ids)
            return self.options(db)

    def get(self, ident, scope=None):
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM memories WHERE scope=? AND id=? "
                "AND (expires IS NULL OR expires>?)",
                (self.key(scope), ident, time.time()),
            ).fetchone()
            if not row:
                return None
            sources = db.execute(
                "SELECT source, conversation FROM sources WHERE memory_id=?", (ident,)
            )
            return {**row, "sources": [dict(s) for s in sources]}

    def save(self, text, **kwargs):
        with self.connect(write=True) as db:
            return self.insert(db, text, **kwargs)

    def insert(
        self,
        db,
        text,
        *,
        scope=None,
        kind="fact",
        origin="user",
        source="manual",
        conversation="",
        confirmed=True,
        shared=False,
        occurred=None,
        learned=None,
        importance=0.5,
        confidence=1.0,
        subject=None,
    ):
        from openjarvis.memory.timeline import subject_for

        key = self.key(scope)
        text = text.strip()
        if (
            not text
            or len(text) > 4000
            or not 0 <= importance <= 1
            or not 0 <= confidence <= 1
        ):
            raise ValueError("Invalid memory")
        fingerprint = digest(text)
        if db.execute(
            "SELECT 1 FROM blocked WHERE scope=? AND fingerprint=?", (key, fingerprint)
        ).fetchone():
            return None
        now = time.time()
        learned = now if learned is None else learned
        occurred = learned if occurred is None else occurred
        ident = uuid.uuid4().hex
        # A duplicate may add a source, never promote trust or expand disclosure.
        db.execute(
            """INSERT INTO memories
            (id,scope,text,fingerprint,kind,origin,confirmed,shared,
                confidence,importance,learned,occurred,expires,valid_from,subject)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(scope,fingerprint) DO NOTHING""",
            (
                ident,
                key,
                text,
                fingerprint,
                kind,
                origin,
                confirmed,
                bool(shared and confirmed),
                confidence,
                importance,
                learned,
                occurred,
                None if confirmed else now + 30 * 86400,
                occurred,
                subject or subject_for(text),
            ),
        )
        stored = db.execute(
            "SELECT id FROM memories WHERE scope=? AND fingerprint=?",
            (key, fingerprint),
        ).fetchone()[0]
        db.execute(
            "INSERT OR IGNORE INTO sources VALUES (?,?,?)",
            (stored, source, conversation),
        )
        return stored

    def migrate(self, path):
        """Import local JSONL once, preserving the original file and privacy."""
        path = Path(path)
        if not path.is_file():
            return 0
        key = self.scope.key
        with self.connect(write=True) as db:
            if db.execute(
                "SELECT 1 FROM settings WHERE scope=? AND name='imported'", (key,)
            ).fetchone():
                return 0
            count = 0
            with path.open(encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError("Expected a legacy fact object")
                    tier = row.get("trust", "")
                    if tier not in ("", "auto", "trusted"):
                        continue
                    source = row.get("source") or "legacy"
                    if not isinstance(row.get("text"), str) or not isinstance(
                        source, str
                    ):
                        raise ValueError("Invalid legacy fact or source")
                    learned = float(row.get("created_at") or 0)
                    if not math.isfinite(learned):
                        raise ValueError("Invalid legacy date")
                    self.insert(
                        db,
                        row["text"],
                        source=source,
                        origin="import",
                        confirmed=tier == "trusted",
                        confidence=1 if tier == "trusted" else 0.5,
                        learned=learned or None,
                    )
                    count += 1
            db.execute("INSERT INTO settings VALUES (?, 'imported', '1')", (key,))
            return count
