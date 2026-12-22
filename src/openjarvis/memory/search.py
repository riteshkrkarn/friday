"""Indexed text search and optional, bounded vector retrieval."""

from __future__ import annotations

import heapq
import json
import math
import os
import re

import httpx

from openjarvis.core import ai_metering as meter
from openjarvis.memory.capture import safe_text

INDEX = """
CREATE VIRTUAL TABLE IF NOT EXISTS personal_fts USING fts5(
    text, content='memories', content_rowid='rowid', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS index_memory AFTER INSERT ON memories BEGIN
    INSERT INTO personal_fts(rowid,text) VALUES(new.rowid,new.text);
END;
CREATE TRIGGER IF NOT EXISTS unindex_memory AFTER DELETE ON memories BEGIN
    INSERT INTO personal_fts(personal_fts,rowid,text)
        VALUES('delete',old.rowid,old.text);
END;
CREATE TABLE IF NOT EXISTS vectors(
    id TEXT PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE,
    version TEXT, fingerprint TEXT, vector TEXT
);
CREATE TABLE IF NOT EXISTS buckets(
    scope TEXT, band TEXT, id TEXT REFERENCES vectors(id) ON DELETE CASCADE,
    PRIMARY KEY(scope,band,id)
);
CREATE INDEX IF NOT EXISTS bucket_memory ON buckets(id);
CREATE TRIGGER IF NOT EXISTS reindex_memory AFTER UPDATE
    OF text, shared, confirmed ON memories BEGIN
    INSERT INTO personal_fts(personal_fts,rowid,text)
        VALUES('delete',old.rowid,old.text);
    INSERT INTO personal_fts(rowid,text) VALUES(new.rowid,new.text);
    DELETE FROM vectors WHERE id=old.id;
END;
"""

_STOP = set(
    "a i me my you is are was your that in to what how when who where why for the "
    "did do does "
    "will on it from of about remember memories tell know and with at have "
    "please".split()
)


def terms(text):
    return list(
        dict.fromkeys(
            w
            for w in re.findall(r"[^\W_]+", text.casefold())
            if 1 < len(w) <= 64 and w not in _STOP
        )
    )[:20]


class CloudVectors:
    """Only used after separate consent for embeddings and cloud processing."""

    version = "openai/text-embedding-3-small"

    def embed(self, texts):
        response = meter.post(
            "openai",
            self.version.removeprefix("openai/"),
            httpx.post,
            "https://api.openai.com/v1/embeddings",
            timeout=3,
            headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
            json={"input": texts, "model": self.version.split("/")[1]},
        )
        response.raise_for_status()
        rows = sorted(response.json()["data"], key=lambda row: row["index"])
        if [row["index"] for row in rows] != list(range(len(texts))):
            raise ValueError("Incomplete embeddings")
        return [row["embedding"] for row in rows]


def unit(vector):
    length = math.hypot(*vector)
    if not 0 < length < math.inf or len(vector) > 8192:
        raise ValueError("Unusable vector")
    return [v / length for v in vector]


def bands(vector):
    # Sign bands alone collapse sparse/nonnegative embeddings into a single
    # bucket. Also probe the strongest signed dimensions, independent of order.
    peaks = heapq.nlargest(3, range(len(vector)), key=lambda i: abs(vector[i]))
    keys = [f"peak:{i}:{vector[i] > 0}" for i in peaks if vector[i]]
    return keys + [
        str(i) + ":" + "".join("1" if v >= 0 else "0" for v in vector[i : i + 6])
        for i in range(0, min(24, len(vector)), 6)
    ]


def _semantic(memory, key, query, provider, at):
    from openjarvis.memory.timeline import window

    period, dates = window(at)
    version = "bands2:" + provider.version
    with memory.connect() as db:
        opts = memory.options(db)
        if not (opts["embeddings"] and opts["cloud"] and safe_text(query)):
            return {}
        changes = db.execute(
            f"""SELECT m.* FROM memories m LEFT JOIN vectors v ON v.id=m.id
            WHERE scope=? AND confirmed AND shared {period}
                AND (v.id IS NULL OR v.version!=?)
            ORDER BY occurred DESC LIMIT 16""",
            (key, *dates, version),
        ).fetchall()
        changes = [row for row in changes if safe_text(row["text"])]
        if (
            not changes
            and not db.execute(
                f"""SELECT 1 FROM vectors v JOIN memories m ON m.id=v.id
                WHERE m.scope=? AND version=?
                    AND confirmed AND shared {period} LIMIT 1""",
                (key, version, *dates),
            ).fetchone()
        ):
            return {}
    vectors = [
        unit(v) for v in provider.embed([query] + [row["text"] for row in changes])
    ]
    target = vectors[0]
    with memory.connect(write=True) as db:
        opts = memory.options(db)
        if not opts["cloud"] or not opts["embeddings"]:
            return {}
        for row, vector in zip(changes, vectors[1:], strict=True):
            if len(vector) != len(target):
                raise ValueError("Embedding dimension changed")
            # The user could have revoked sharing during provider I/O.
            changed = db.execute(
                """INSERT OR REPLACE INTO vectors SELECT id,?,fingerprint,?
                FROM memories WHERE id=? AND fingerprint=? AND shared AND confirmed""",
                (version, json.dumps(vector), row["id"], row["fingerprint"]),
            )
            if changed.rowcount:
                db.executemany(
                    "INSERT OR IGNORE INTO buckets VALUES (?,?,?)",
                    [(key, b, row["id"]) for b in bands(vector)],
                )
        candidates = {}
        for band in bands(target):
            for row in db.execute(
                """SELECT v.id,vector FROM buckets b JOIN vectors v ON b.id=v.id
                    WHERE scope=? AND band=? AND version=? LIMIT 48""",
                (key, band, version),
            ):
                candidates[row["id"]] = row["vector"]
    scores = {
        i: math.fsum(a * b for a, b in zip(target, json.loads(v), strict=True))
        for i, v in candidates.items()
    }
    return {i: score for i, score in scores.items() if score >= 0.65}


def search(
    memory,
    query,
    *,
    scope=None,
    kind=None,
    cloud=False,
    semantic=False,
    limit=40,
    at=None,
):
    """Retrieve confirmed evidence, optionally limited to shared records."""
    from openjarvis.memory.timeline import window

    key = memory.key(scope)
    limit = min(50, max(1, limit))
    words = terms(query)
    vectors = {}
    if semantic and words:
        try:
            vectors = _semantic(memory, key, query, memory.embedder, at)
        except (
            httpx.HTTPError,
            ValueError,
            LookupError,
            TypeError,
            OSError,
            RuntimeError,
        ):
            pass  # Optional provider failure must leave local search usable.
    with memory.connect() as db:
        if cloud and not memory.options(db)["cloud"]:
            return []
        conditions = "m.scope=? AND m.confirmed=1"
        validity, dates = window(at)
        conditions += validity
        args = [key, *dates]
        if kind:
            conditions += " AND m.kind=?"
            args.append(kind)
        if cloud:
            conditions += " AND m.shared=1"
        matches = {}
        if words:
            expression = " OR ".join('"' + w + '"' for w in words)
            rows = db.execute(
                f"""SELECT m.* FROM personal_fts
                JOIN memories m ON personal_fts.rowid=m.rowid
                WHERE {conditions} AND personal_fts MATCH ?
                    ORDER BY rank, m.occurred DESC LIMIT ?""",
                (*args, expression, limit),
            )
        elif not query.strip():
            rows = db.execute(
                f"SELECT m.* FROM memories m WHERE {conditions} "
                f"ORDER BY occurred DESC LIMIT ?",
                (*args, limit),
            )
        else:
            return []
        for row in rows:
            matches[row["id"]] = dict(row)
        if vectors:
            marks = ",".join("?" for _ in vectors)
            for row in db.execute(
                f"SELECT m.* FROM memories m WHERE {conditions} AND id IN ({marks})",
                (*args, *vectors),
            ):
                matches[row["id"]] = {**row, "similarity": vectors[row["id"]]}
        rows = list(matches.values())
        if vectors and len(rows) > limit:
            # Reserve room for independent semantic evidence before final reranking.
            semantic_rows = sorted(
                (r for r in rows if "similarity" in r), key=lambda r: -r["similarity"]
            )[: max(1, limit // 3)]
            selected = {r["id"] for r in semantic_rows}
            rows = semantic_rows + [r for r in rows if r["id"] not in selected]
        return rows[:limit]
