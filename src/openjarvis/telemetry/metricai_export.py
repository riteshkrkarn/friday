"""Durable metadata-only delivery. No provider calls or routing live here."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)


class Outbox:
    """One sender per runtime. Concurrent processes can safely replay the same key."""

    def __init__(self, path: str, key: str, *, client=None, capacity=10000):
        self._key = key
        self._client = client
        self._capacity = capacity
        # Never replay an old project's backlog to a replacement credential.
        self._owner = hashlib.sha256(key.encode()).hexdigest()
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lost = 0
        self._error = ""
        self._closed = False
        self._path = path
        db_path = Path(path).expanduser()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(db_path), timeout=0.1, check_same_thread=False)
        self._db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY, owner TEXT NOT NULL, event_id TEXT UNIQUE,
                session TEXT NOT NULL, body TEXT NOT NULL, failures INTEGER DEFAULT 0,
                due REAL DEFAULT 0, delivered INTEGER DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS pending ON events(owner, delivered, seq);
            CREATE INDEX IF NOT EXISTS sessions ON events(session, delivered, seq);
            CREATE TABLE IF NOT EXISTS counters (
                owner TEXT PRIMARY KEY, dropped INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS identities (
                owner TEXT PRIMARY KEY, user_id TEXT NOT NULL
            );
        """)
        with self._db:
            self._db.execute(
                "INSERT OR IGNORE INTO identities VALUES(?, ?)",
                (self._owner, uuid4().hex),
            )
            self._user = self._db.execute(
                "SELECT user_id FROM identities WHERE owner=?", (self._owner,)
            ).fetchone()[0]

    def matches(self, path, key):
        return self._path == path and self._key == key

    def start(self):
        self._thread = threading.Thread(
            target=self._work, name="friday-metricai", daemon=True
        )
        self._thread.start()

    def put(self, event: dict[str, Any]) -> None:
        try:
            with self._lock, self._db:
                if self._closed:
                    return
                self._db.execute("BEGIN IMMEDIATE")
                count = self._db.execute(
                    "SELECT count(*) FROM events WHERE delivered=0 AND owner=?",
                    (self._owner,),
                ).fetchone()[0]
                if count >= self._capacity:
                    self._db.execute(
                        "INSERT INTO counters VALUES(?,1) ON CONFLICT(owner) "
                        "DO UPDATE SET dropped=dropped+1",
                        (self._owner,),
                    )
                    self._error = "queue_full"
                    return
                self._db.execute(
                    "INSERT OR IGNORE INTO events(owner,event_id,session,body) "
                    "VALUES(?,?,?,?)",
                    (
                        self._owner,
                        event["idempotency_key"],
                        event["session_id"],
                        json.dumps(dict(event, user_id=self._user), allow_nan=False),
                    ),
                )
            self._wake.set()
        except (sqlite3.Error, ValueError, TypeError):
            self._lost += 1
            self._error = "storage_error"

    def send_one(self) -> bool:
        """Hold the database lock only during local work. Close sessions in order."""
        with self._lock:
            row = self._db.execute(
                """SELECT seq,body,failures FROM events e
                   WHERE owner=? AND delivered=0 AND due<=?
                   AND NOT EXISTS (SELECT 1 FROM events prior WHERE
                       prior.session=e.session AND prior.delivered=0
                       AND prior.seq<e.seq)
                   ORDER BY seq LIMIT 1""",
                (self._owner, time.time()),
            ).fetchone()
        if not row:
            return False
        seq, body, failures = row
        try:
            if self._client is None:
                from metricai import MetricAI, RetryConfig

                # We own the queue. SDK background mode returns before acknowledgement.
                self._client = MetricAI(
                    api_key=self._key,
                    llm_keys={},
                    active_providers=(),
                    background_telemetry=False,
                    raise_on_error=True,
                    retry_config=RetryConfig(max_retries=0),
                    enable_buffer=False,
                    telemetry_timeout_seconds=3,
                )
            result = self._client.track(**json.loads(body))
            if (
                not result
                or not result.get("ok")
                or not 200 <= result["status_code"] < 300
            ):
                raise RuntimeError("unacknowledged")
        except Exception as exc:
            # Do not log the SDK exception, which can contain headers or bodies.
            self._error = (
                "sdk_missing" if isinstance(exc, ImportError) else "delivery_failed"
            )
            status = getattr(getattr(exc, "response", None), "status_code", None)
            delay = min(300, 2 ** min(failures, 9))
            if status == 429:
                delay = max(60, delay)
            with self._lock, self._db:
                self._db.execute(
                    "UPDATE events SET failures=failures+1,due=? "
                    "WHERE seq=? AND delivered=0",
                    (time.time() + delay, seq),
                )
            return False
        with self._lock, self._db:
            self._db.execute("UPDATE events SET delivered=1 WHERE seq=?", (seq,))
            # Retain only recent metadata for the local dashboard.
            self._db.execute(
                "DELETE FROM events WHERE delivered=1 AND seq <= "
                "(SELECT seq FROM events WHERE delivered=1 "
                "ORDER BY seq DESC LIMIT 1 OFFSET 200)"
            )
            self._error = ""
        return True

    def status(self) -> dict:
        with self._lock:
            pending, retrying = self._db.execute(
                "SELECT count(*),count(CASE WHEN failures>0 THEN 1 END) "
                "FROM events WHERE owner=? AND delivered=0",
                (self._owner,),
            ).fetchone()
            dropped = self._db.execute(
                "SELECT dropped FROM counters WHERE owner=?", (self._owner,)
            ).fetchone()
            rows = self._db.execute(
                "SELECT body FROM events WHERE owner=? ORDER BY seq DESC LIMIT 60",
                (self._owner,),
            ).fetchall()
        calls = []
        for (body,) in rows:
            data = json.loads(body)
            if data.get("event_type") == "session_close":
                continue
            calls.append(
                {
                    k: data.get(k)
                    for k in (
                        "session_id",
                        "agent_id",
                        "provider",
                        "model",
                        "input_tokens",
                        "output_tokens",
                        "latency_ms",
                        "success",
                        "extra",
                        "modalities",
                    )
                }
            )
        return dict(
            enabled=True,
            error=self._error,
            queued=pending,
            retrying=retrying,
            dropped=self._lost + (dropped[0] if dropped else 0),
            calls=calls[:20],
        )

    def _work(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    if self.send_one():
                        continue
                except Exception:
                    self._error = "storage_error"
                self._wake.wait(1)
                self._wake.clear()
            # The caller waits for a bounded time. Unsent records survive a restart.
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline and self.send_one():
                pass
        finally:
            self._dispose()

    def _dispose(self):
        with self._lock:
            self._closed = True
            self._db.close()
        if self._client is not None:
            self._client.shutdown()

    def close(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(1.5)
        elif not self._closed:
            self._dispose()
