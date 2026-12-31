"""Optional daily catalog sync and local, once-a-day match summaries."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import closing
from datetime import datetime
from pathlib import Path

from filelock import FileLock, Timeout
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from friday.core.paths import get_config_dir
from friday.hackathons.catalog import Catalog
from friday.hackathons.discovery import refresh
from friday.hackathons.models import match_event
from friday.learning.assistance import preferences

logger = logging.getLogger(__name__)


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool = False
    local_time: str = Field("08:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    alerts: StrictBool = False

    @model_validator(mode="after")
    def require_refresh(self):
        if self.alerts and not self.enabled:
            raise ValueError("Enable daily refresh for match alerts.")
        return self


def refresh_lock(catalog: Catalog) -> FileLock:
    # Shared by the HTTP endpoint and all Friday workers for this profile.
    return FileLock(
        str(Path(catalog._db_path).resolve()) + ".hackathons.lock", timeout=0
    )


def _row(db: sqlite3.Connection):
    return db.execute("SELECT * FROM hackathon_schedule WHERE id=1").fetchone()


def _saved_row(db_path: str) -> sqlite3.Row | None:
    # Startup and sidebar polling must not create the item DB or run migrations.
    path = Path(db_path) if db_path else get_config_dir() / "items.db"
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='hackathon_schedule'"
        ).fetchone():
            return _row(db)
    return None


def schedule_status(db_path: str) -> dict:
    row = _saved_row(db_path)
    settings = (
        Schedule()
        if not row
        else Schedule(
            enabled=bool(row["enabled"]),
            local_time=row["local_time"],
            alerts=bool(row["alerts"]),
        )
    )
    return {
        **settings.model_dump(),
        "timezone": datetime.now().astimezone().tzname(),
        "last_run_day": row["last_run_day"] if row else None,
        "last_status": row["last_status"] if row else None,
        "summary": {
            "day": row["digest_day"],
            "events": json.loads(row["digest"]),
            "unread": bool(row["unread"]),
        }
        if row and row["alerts"] and row["digest"]
        else None,
    }


def save_schedule(db: sqlite3.Connection, settings: Schedule) -> None:
    with db:
        db.execute(
            """INSERT INTO hackathon_schedule(id, enabled, local_time, alerts)
               VALUES(1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET
               enabled=excluded.enabled, local_time=excluded.local_time,
               alerts=excluded.alerts,
               initialized=CASE WHEN excluded.alerts THEN initialized ELSE '[]' END,
               pending=pending AND excluded.alerts, unread=unread AND excluded.alerts,
               digest=CASE WHEN excluded.alerts THEN digest END""",
            (settings.enabled, settings.local_time, settings.alerts),
        )


def mark_read(db: sqlite3.Connection, day: str) -> None:
    with db:
        db.execute("UPDATE hackathon_schedule SET unread=0 WHERE digest_day=?", (day,))


def _summarize(catalog: Catalog, now: datetime, row: sqlite3.Row) -> None:
    """Baseline each source on its first success. Never trust stale feed data."""
    db = catalog._conn
    ready = set(json.loads(row["initialized"]))
    fresh = {
        name
        for name, state in catalog.sources().items()
        if state["last_success_at"] and not state["error"]
    }
    prefs = preferences(db)
    day = now.date().isoformat()
    defer = prefs.pause_reminders or prefs.quiet(now) or row["digest_day"] == day
    profiles = catalog.profiles()
    if not any(profile.active for profile in profiles.values()):
        db.execute("UPDATE hackathon_schedule SET initialized='[]', pending=0")
        return
    seen = {r[0] for r in db.execute("SELECT identity FROM hackathon_seen")}
    additions = set()
    events = []
    pending = False
    for event in catalog._events():
        listings = [entry for entry in event["listings"] if entry.source in fresh]
        if not listings or match_event(listings, profiles).match != "matched":
            continue
        keys = {f"{entry.source}:{entry.external_id}" for entry in listings}
        keys.add(listings[0].canonical_url)
        if (
            keys.isdisjoint(seen)
            and any(entry.source in ready for entry in listings)
            and not event["ignored"]
            and not event["item"]
            and not any(
                (entry.registration_ends_at and entry.registration_ends_at <= now)
                or (
                    entry.submission_deadline and entry.submission_deadline < now.date()
                )
                or (entry.ends_at and entry.ends_at <= now)
                for entry in listings
            )
        ):
            if defer:
                # Recheck current filters, tracking and dates after quiet hours.
                pending = True
                continue
            entry = listings[0]
            events.append(
                {
                    "id": f"{entry.source}:{entry.external_id}",
                    "title": entry.title,
                    "url": str(entry.url),
                }
            )
        additions.update(keys - seen)
    db.executemany(
        "INSERT OR IGNORE INTO hackathon_seen VALUES(?)", [(k,) for k in additions]
    )
    db.execute(
        "UPDATE hackathon_schedule SET initialized=?, pending=? WHERE id=1",
        (json.dumps(sorted(ready | fresh)), pending),
    )
    if events:
        db.execute(
            "UPDATE hackathon_schedule SET digest_day=?, digest=?, unread=1 WHERE id=1",
            (day, json.dumps(events)),
        )


def _now() -> datetime:
    return datetime.now().astimezone()


def _due(row, now: datetime) -> bool:
    return (
        row
        and row["enabled"]
        and row["last_run_day"] != now.date().isoformat()
        and now.strftime("%H:%M") >= row["local_time"]
    )


class DiscoveryScheduler:
    """Local server time, one attempt per day, including a late startup."""

    def __init__(self, db_path: str = "", *, clock=_now, runner=refresh):
        self.path = db_path or str(get_config_dir() / "items.db")
        self.clock = clock
        self.runner = runner
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._thread = None

    def start_if_enabled(self) -> None:
        row = _saved_row(self.path)
        if row and row["enabled"]:
            self.start()

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                self._wake.set()
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, name="hackathon-discovery", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=1)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                self.check()
            except Exception:
                logger.exception("Hackathon discovery check failed")
            self._wake.wait(60)

    def check(self) -> None:
        row = _saved_row(self.path)
        now = self.clock()
        if not row or not row["enabled"] or not (_due(row, now) or row["pending"]):
            return
        with Catalog(self.path) as catalog:
            db = catalog._conn
            if not _due(row, now):
                prefs = preferences(db)
                if prefs.pause_reminders or prefs.quiet(now):
                    return
            try:
                with refresh_lock(catalog):
                    # Recheck once we own the lock. Never hold a DB write
                    # transaction while waiting for the public APIs.
                    row = _row(db)
                    report = self.runner(catalog) if _due(row, now) else None
                    with db:
                        catalog.lock_for_selection()
                        row = _row(db)
                        if report:
                            db.execute(
                                """UPDATE hackathon_schedule
                                   SET last_run_day=?, last_status=? WHERE id=1""",
                                (now.date().isoformat(), report["status"]),
                            )
                        if row["alerts"] and (report or row["pending"]):
                            _summarize(catalog, self.clock(), row)
            except Timeout:
                # Manual refresh or another server has the lock. Retry next tick.
                return
