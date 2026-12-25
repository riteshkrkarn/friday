"""Local provider metadata. The exporter never reads this database."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)


class UsageMonitor:
    """Store only numeric usage and normalized labels, independently of export."""

    def __init__(self, path, exporter=None, export_error=""):
        self.exporter = exporter
        self.quotas = None
        self.export_error = export_error
        self.path = Path(path).expanduser().with_suffix(".ai.db") if path else None
        self.lost = 0
        self.lock = threading.Lock()
        self.db = None
        self.closed = False

    def _database(self):
        if self.db is None:
            path = Path(self.path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(path), timeout=0.1, check_same_thread=False)
            try:
                db.row_factory = sqlite3.Row
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS ai_attempts (
                        seq INTEGER PRIMARY KEY, at REAL NOT NULL, run TEXT NOT NULL,
                        kind TEXT NOT NULL, body TEXT NOT NULL, outcome TEXT
                    );
                    CREATE INDEX IF NOT EXISTS ai_time ON ai_attempts(at);
                    CREATE INDEX IF NOT EXISTS ai_run ON ai_attempts(run);
                    CREATE TABLE IF NOT EXISTS chat_latency (
                        run TEXT PRIMARY KEY, at REAL NOT NULL, body TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS chat_latency_time ON chat_latency(at);
                """)
            except Exception:
                db.close()
                raise
            self.db = db
        return self.db

    def put(
        self,
        event,
        *,
        kind="initial",
        estimated=None,
        started=None,
        outcome=None,
        timing=None,
        compression=None,
    ):
        if self.exporter:
            self.exporter.put(event)
        if not self.path:
            return
        with self.lock:
            if self.closed:
                return
            try:
                if event.get("event_type") == "session_close":
                    if outcome:
                        with self._database() as db:
                            db.execute(
                                "UPDATE ai_attempts SET outcome=? WHERE run=?",
                                (outcome, event["session_id"]),
                            )
                    return
                data = {
                    k: event.get(k)
                    for k in (
                        "agent_id",
                        "provider",
                        "model",
                        "success",
                        "input_tokens",
                        "output_tokens",
                        "latency_ms",
                        "first_token_latency_ms",
                        "stream",
                        "stream_interrupted",
                        "modalities",
                    )
                }
                # Per-request breakdown stays in the local database, outside the
                # event sent to the optional exporter.
                if timing:
                    data["timing"] = timing
                if compression and event.get("success") and kind != "report":
                    before, after, recoveries = compression
                    data["compression"] = dict(
                        before=before,
                        after=after,
                        recoveries=recoveries,
                    )
                extra = event["extra"]
                data["extra"] = {
                    k: extra[k]
                    for k in (
                        "provider_status",
                        "cache_read_tokens",
                        "thinking_tokens",
                        "credits",
                        "source",
                    )
                    if k in extra
                }
                original = extra.get("metadata", {}).get("original_model_id")
                if original:
                    data["extra"]["original_model_id"] = original
                if data["input_tokens"] is None and estimated is not None:
                    data["estimated_input_tokens"] = estimated
                now = time.time()
                with self._database() as db:
                    db.execute(
                        "INSERT INTO ai_attempts(at,run,kind,body) VALUES(?,?,?,?)",
                        (started or now, event["session_id"], kind, json.dumps(data)),
                    )
                    db.execute(
                        "DELETE FROM ai_attempts WHERE at < ?", (now - 7 * 86400,)
                    )
            except Exception:
                self.lost += 1
                logger.warning("Local AI usage record unavailable")

    def record_chat_latency(self, session, data):
        """Chat timing is local, including runs without any model calls."""
        if not self.path:
            return
        with self.lock:
            if self.closed:
                return
            try:
                now = time.time()
                with self._database() as db:
                    db.execute(
                        "INSERT INTO chat_latency(run,at,body) VALUES(?,?,?)",
                        (session, now, json.dumps(data)),
                    )
                    db.execute(
                        "DELETE FROM chat_latency WHERE at < ?", (now - 7 * 86400,)
                    )
            except Exception:
                self.lost += 1
                logger.warning("Local chat latency record unavailable")

    def status(self):
        status = dict(
            enabled=bool(self.path or self.exporter),
            exporting=bool(self.exporter),
            local=bool(self.path),
            error=self.export_error,
            queued=0,
            retrying=0,
            dropped=0,
            calls=[],
        )
        if self.exporter:
            try:
                status.update(self.exporter.status())
            except sqlite3.Error:
                status["error"] = "storage_error"
        if not self.path:
            return status
        now = time.time()
        with self.lock:
            status["local_dropped"] = self.lost
            try:
                db = self._database()
                status["chat_latency"] = [
                    dict(json.loads(r["body"]), session_id=r["run"], at=r["at"])
                    for r in db.execute(
                        "SELECT * FROM chat_latency WHERE at >= ? "
                        "ORDER BY at DESC, rowid DESC LIMIT 20",
                        (now - 7 * 86400,),
                    )
                ]
                status["calls"] = [
                    dict(
                        json.loads(r["body"]),
                        session_id=r["run"],
                        at=r["at"],
                        kind=r["kind"],
                        outcome=r["outcome"],
                    )
                    for r in db.execute(
                        "SELECT * FROM ai_attempts WHERE at >= ? "
                        "ORDER BY seq DESC LIMIT 20",
                        (now - 7 * 86400,),
                    )
                ]
                # Keep missing counts NULL. Cached input is a subset of input.
                status["last_24h"] = [
                    dict(r)
                    for r in db.execute(
                        """
                    SELECT json_extract(body,'$.provider') AS provider,
                           json_extract(body,'$.model') AS model,
                           count(*) AS attempts, sum(at >= ?) AS last_minute,
                           sum(kind='retry') AS retries,
                           sum(kind='fallback') AS fallbacks,
                           sum(json_extract(body,'$.success')=0) AS failures,
                           count(*) FILTER (WHERE
                               json_extract(body,'$.extra.provider_status')=429
                           ) AS limited,
                           sum(json_extract(body,'$.input_tokens')) AS input_tokens,
                           sum(json_extract(body,'$.extra.cache_read_tokens'))
                               AS cached_tokens,
                           sum(json_extract(body,'$.output_tokens')) AS output_tokens,
                           count(*) FILTER (WHERE
                               json_extract(body,'$.input_tokens') IS NULL
                               OR json_extract(body,'$.output_tokens') IS NULL
                           ) AS missing_usage
                    FROM ai_attempts WHERE at >= ? AND kind != 'report'
                    GROUP BY provider, model ORDER BY attempts DESC, provider, model
                """,
                        (now - 60, now - 86400),
                    )
                ]
                status["agent_runs"] = dict(
                    db.execute(
                        """
                    SELECT outcome, count(DISTINCT run) FROM ai_attempts
                    WHERE at >= ? AND outcome IS NOT NULL GROUP BY outcome
                """,
                        (now - 86400,),
                    )
                )
            except (OSError, sqlite3.Error, ValueError):
                status["local_error"] = True
        return status

    def compression(self):
        """Successful native Chat steps, including tools. Local estimates only."""
        if not self.path:
            return None
        with self.lock:
            try:
                if self.closed:
                    return None
                if self.db is None and not self.path.exists():
                    return []
                return [
                    dict(row)
                    for row in self._database().execute(
                        """
                    SELECT json_extract(body, '$.provider') AS provider,
                           json_extract(body, '$.model') AS model,
                           count(*) AS steps,
                           sum(json_extract(body, '$.compression.before')) AS original,
                           sum(json_extract(body, '$.compression.after')) AS optimized,
                           sum(json_extract(body, '$.compression.recoveries'))
                               AS recoveries
                      FROM ai_attempts
                     WHERE at >= ? AND json_type(body, '$.compression') = 'object'
                     GROUP BY provider, model ORDER BY steps DESC, model
                    """,
                        (time.time() - 86400,),
                    )
                ]
            except (OSError, sqlite3.Error):
                return None

    def clear_local(self):
        if not self.path:
            return 0
        with self.lock, self._database() as db:
            chats = db.execute("DELETE FROM chat_latency").rowcount
            return chats + db.execute("DELETE FROM ai_attempts").rowcount

    def close(self):
        with self.lock:
            self.closed = True
            if self.db:
                self.db.close()
        if self.exporter:
            self.exporter.close()
