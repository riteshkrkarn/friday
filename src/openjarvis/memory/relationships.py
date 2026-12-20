"""Typed entities join memories without relying on a person's display name."""

import uuid

from openjarvis.memory.search import terms

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities(
    id TEXT PRIMARY KEY, scope TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
    item_id TEXT, UNIQUE(scope,item_id)
);
CREATE TABLE IF NOT EXISTS names(
    scope TEXT, word TEXT, entity TEXT REFERENCES entities ON DELETE CASCADE,
    PRIMARY KEY(scope,word,entity)
);
CREATE TABLE IF NOT EXISTS links(
    entity TEXT REFERENCES entities ON DELETE CASCADE,
    memory TEXT REFERENCES memories ON DELETE CASCADE,
    relation TEXT NOT NULL, PRIMARY KEY(entity,memory)
);
CREATE INDEX IF NOT EXISTS linked_memory ON links(memory,entity);
CREATE TRIGGER IF NOT EXISTS prune_entity AFTER DELETE ON links
WHEN NOT EXISTS (SELECT 1 FROM links WHERE entity=old.entity)
BEGIN DELETE FROM entities WHERE id=old.entity; END;
"""


def link(
    memory,
    ident,
    *,
    scope=None,
    entity=None,
    name="",
    kind="person",
    relation="mentions",
    item_id=None,
):
    """Create a new entity unless an explicit ID is supplied. Never merge on name."""
    key = memory.key(scope)
    with memory.connect(write=True) as db:
        if not db.execute(
            "SELECT 1 FROM memories WHERE scope=? AND id=? AND confirmed", (key, ident)
        ).fetchone():
            raise ValueError("Select a confirmed memory in this scope")
        if entity:
            if not db.execute(
                "SELECT 1 FROM entities WHERE id=? AND scope=?", (entity, key)
            ).fetchone():
                raise ValueError("Unknown entity")
        else:
            if not name.strip() or kind not in {
                "person",
                "event",
                "project",
                "task",
                "decision",
            }:
                raise ValueError("Specify a name and entity type")
            entity = uuid.uuid4().hex
            db.execute(
                "INSERT INTO entities VALUES (?,?,?,?,?)",
                (entity, key, name.strip(), kind, item_id),
            )
            db.executemany(
                "INSERT INTO names VALUES (?,?,?)",
                [(key, w, entity) for w in terms(name)],
            )
        db.execute(
            """INSERT INTO links VALUES (?,?,?) ON CONFLICT(entity,memory)
                       DO UPDATE SET relation=excluded.relation""",
            (entity, ident, relation),
        )
        return entity


def references(memory, ident, scope=None):
    with memory.connect() as db:
        rows = db.execute(
            """SELECT id,name,kind,item_id,relation FROM links
                JOIN entities ON entity=id
            WHERE scope=? AND memory=? ORDER BY name,id""",
            (memory.key(scope), ident),
        )
        return [dict(row) for row in rows]


def associated(
    memory, query, seeds, *, scope=None, cloud=False, entity=None, limit=12, at=None
):
    """One hop from eligible seeds or a named entity. Return ambiguity separately."""
    key = memory.key(scope)
    from openjarvis.memory.timeline import window

    validity, dates = window(at)
    gate = validity + (" AND m.shared=1" if cloud else "")
    with memory.connect() as db:
        if cloud and not memory.options(db)["cloud"]:
            return [], False
        if not entity:
            # Stop before automatically crossing either of two same-name people.
            for word in terms(query):
                candidates = db.execute(
                    f"""SELECT DISTINCT n.entity FROM names n JOIN links l
                    ON n.entity=l.entity JOIN memories m ON l.memory=m.id
                    WHERE n.scope=? AND word=? AND m.scope=?
                        AND m.confirmed {gate} LIMIT 2""",
                    (key, word, key, *dates),
                ).fetchall()
                if len(candidates) > 1:
                    return [], True
                if candidates:
                    entity = candidates[0][0]
                    break
        if entity:
            ids = [entity]
        else:
            ids = []
            for row in seeds[:4]:
                ids.extend(
                    r[0]
                    for r in db.execute(
                        f"""SELECT entity FROM links JOIN memories m
                    ON m.id=memory WHERE memory=? AND m.scope=?
                        AND m.confirmed {gate} LIMIT 3""",
                        (row["id"], key, *dates),
                    )
                )
        if not ids:
            return [], False
        marks = ",".join("?" for _ in ids)
        rows = db.execute(
            f"""SELECT DISTINCT m.* FROM links JOIN memories m ON memory=m.id
            WHERE entity IN ({marks}) AND m.scope=? AND m.confirmed {gate}
            ORDER BY m.occurred DESC LIMIT ?""",
            (*ids, key, *dates, min(12, max(1, limit))),
        )
        return [{**r, "related": True} for r in rows], False
