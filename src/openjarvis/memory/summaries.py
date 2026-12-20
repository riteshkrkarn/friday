"""On-demand local rollups. Only cached intervals containing a changed event expire."""

import json
import time
from datetime import date, datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS rollups(
    scope TEXT, period TEXT, cloud INTEGER, start REAL, end REAL, payload TEXT,
    PRIMARY KEY(scope,period,cloud)
);
"""
for event, ref in (
    ("INSERT", "new"),
    ("DELETE", "old"),
    ("UPDATE", "old"),
    ("UPDATE", "new"),
):
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS invalidate_{event}_{ref} AFTER {event} ON memories
    BEGIN
        DELETE FROM rollups WHERE scope={ref}.scope
            AND start<={ref}.occurred AND end>{ref}.occurred;
    END;
    """


def interval(period):
    """ISO date, ISO week, month or year, all in UTC."""
    if len(period) == 4:
        start = date(int(period), 1, 1)
        end = start.replace(year=start.year + 1)
    elif len(period) == 7:
        start = date.fromisoformat(period + "-01")
        end = (start + timedelta(days=32)).replace(day=1)
    elif len(period) == 8 and "-W" in period:
        start = date.fromisoformat(period + "-1")
        end = start + timedelta(days=7)
    elif len(period) == 10:
        start = date.fromisoformat(period)
        end = start + timedelta(days=1)
    else:
        raise ValueError("Use YYYY, YYYY-MM, YYYY-Www or YYYY-MM-DD")
    return tuple(
        datetime.combine(d, datetime.min.time(), timezone.utc).timestamp()
        for d in (start, end)
    )


def summary(memory, period, *, scope=None, cloud=False):
    """Count confirmed records and include a bounded evidence trail."""
    start, end = interval(period)
    key = memory.key(scope)
    with memory.connect(write=True) as db:
        if cloud and not memory.options(db)["cloud"]:
            return None
        cached = db.execute(
            "SELECT payload FROM rollups WHERE scope=? AND period=? AND cloud=?",
            (key, period, cloud),
        ).fetchone()
        if cached:
            return json.loads(cached[0])
        # Corrections invalidate the old interval too. Do not restate obsolete facts.
        where = """scope=? AND confirmed AND occurred>=? AND occurred<?
            AND valid_until IS NULL
                   AND (shared OR ?=0)"""
        params = (key, start, end, cloud)
        counts = dict(
            db.execute(
                f"SELECT kind,count(*) FROM memories WHERE {where} GROUP BY kind",
                params,
            )
        )
        evidence = [
            dict(row)
            for row in db.execute(
                f"""SELECT id,kind,occurred,substr(text,1,200) AS text
            FROM memories WHERE {where}
                ORDER BY importance DESC,occurred DESC,id LIMIT 8""",
                params,
            )
        ]
        result = dict(
            period=period,
            counts=counts,
            highlights=evidence,
            generated=time.time(),
            more=sum(counts.values()) > len(evidence),
        )
        if counts:
            db.execute(
                "INSERT INTO rollups VALUES (?,?,?,?,?,?)",
                (key, period, cloud, start, end, json.dumps(result)),
            )
        return result
