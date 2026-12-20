"""Run Friday's reminder check once per local day while the server is running."""

from __future__ import annotations

import logging
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from openjarvis.core.paths import get_config_dir
from openjarvis.learning.assistance import preferences
from openjarvis.reminders.delivery import DeliveryConflict, deliver_once, receipt
from openjarvis.reminders.service import (
    DeliveryReport,
    ReminderDigest,
    WebNotificationStore,
    build_reminder_digest,
    deliver_reminder,
)

logger = logging.getLogger(__name__)
_CLAIM_LEASE_SECONDS = 600


class DailyReminderScheduler:
    """Schedule a direct reminder check, with a persistent daily claim."""

    def __init__(
        self,
        *,
        db_path: Optional[str] = None,
        hour: int = 8,
        minute: int = 0,
        within_days: int = 2,
        poll_interval: int = 60,
        clock: Optional[Callable[[], datetime]] = None,
        run: Optional[Callable[..., object]] = None,
        deliver: Optional[Callable[..., object]] = None,
    ) -> None:
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError("Reminder time must be a valid hour and minute")
        if within_days < 0 or poll_interval < 1:
            raise ValueError("Reminder days and polling interval must be positive")
        self._db_path = db_path or str(get_config_dir() / "items.db")
        self._hour, self._minute = hour, minute
        self._within_days = within_days
        self._poll_interval = poll_interval
        self._clock = clock or (lambda: datetime.now().astimezone())
        self._run = run or self._daily_digest
        self._deliver = deliver or deliver_reminder
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def is_running(self) -> bool:
        """Whether the background reminder loop can still run."""
        return bool(
            self._thread and self._thread.is_alive() and not self._stop.is_set()
        )

    def _claim(self, job: str, day: str, now: datetime) -> Optional[str]:
        """Claim a run atomically, recovering claims abandoned by a crash."""
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        owner = uuid.uuid4().hex
        timestamp = now.timestamp()
        with sqlite3.connect(self._db_path, timeout=10) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS reminder_claims "
                "(job TEXT NOT NULL, day TEXT NOT NULL, status TEXT NOT NULL, "
                "owner TEXT NOT NULL, claimed_at REAL NOT NULL, PRIMARY KEY(job, day))"
            )
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            # Previous versions stored completed claims without a status.
            if "reminder_runs" in tables:
                conn.execute(
                    "INSERT OR IGNORE INTO reminder_claims "
                    "SELECT 'daily', day, 'done', '', 0 FROM reminder_runs"
                )
            if "rule_reminder_runs" in tables:
                conn.execute(
                    "INSERT OR IGNORE INTO reminder_claims "
                    "SELECT 'rule:' || rule_id, day, 'done', '', 0 "
                    "FROM rule_reminder_runs"
                )
            claimed = conn.execute(
                "INSERT OR IGNORE INTO reminder_claims VALUES (?, ?, 'running', ?, ?)",
                (job, day, owner, timestamp),
            ).rowcount
            if not claimed:
                claimed = conn.execute(
                    "UPDATE reminder_claims SET owner = ?, claimed_at = ? "
                    "WHERE job = ? AND day = ? AND status = 'running' "
                    "AND claimed_at < ?",
                    (owner, timestamp, job, day, timestamp - _CLAIM_LEASE_SECONDS),
                ).rowcount
        return owner if claimed else None

    def _finish_claim(self, job: str, day: str, owner: str, *, success: bool) -> None:
        with sqlite3.connect(self._db_path, timeout=10) as conn:
            if success:
                conn.execute(
                    "UPDATE reminder_claims SET status = 'done' "
                    "WHERE job = ? AND day = ? AND owner = ?",
                    (job, day, owner),
                )
            else:
                conn.execute(
                    "DELETE FROM reminder_claims "
                    "WHERE job = ? AND day = ? AND owner = ?",
                    (job, day, owner),
                )

    def _send_once(self, job, day, digest, web, *, force=False):
        def send():
            report = self._deliver(digest, web_store=web, force=force)
            if isinstance(report, DeliveryReport):
                return receipt(report)
            # Injected scheduler callbacks may only acknowledge completion.
            return {"status": "completed"}

        try:
            result = deliver_once(
                self._db_path, f"schedule:{job}:{day}", {}, send, scheduled=(job, day)
            )
        except DeliveryConflict:
            logger.warning("Earlier reminder delivery is unverified. Check channels.")
            return False
        if result["status"] in {"unconfirmed", "partial"}:
            logger.warning("Scheduled reminder delivery was %s", result["status"])
        return result["status"] not in {"unconfirmed", "skipped"}

    def _daily_digest(self, **kwargs):
        from openjarvis.tools.item_store import ItemStore

        with (
            ItemStore(self._db_path) as items,
            WebNotificationStore(self._db_path) as web,
        ):
            digest = build_reminder_digest(items, **kwargs)
            return self._send_once("daily", kwargs["today"].isoformat(), digest, web)

    def _permitted(self, now, rule=None) -> bool:
        from openjarvis.learning.repetition import RepetitionStore

        with RepetitionStore(self._db_path) as store:
            settings = preferences(store._conn)
            if settings.pause_reminders or settings.quiet(now):
                return False
            return rule is None or store.get_rule(rule.id) == rule

    def check(self) -> bool:
        """Run today's check once after its scheduled time; return whether run."""
        now = self._clock()
        if (now.hour, now.minute) < (self._hour, self._minute):
            return False
        day = now.date().isoformat()
        if not self._permitted(now):
            return False
        owner = self._claim("daily", day, now)
        if owner is None:
            return False
        try:
            current = self._clock()
            if current.date() != now.date() or not self._permitted(current):
                self._finish_claim("daily", day, owner, success=False)
                return False
            self._run(within_days=self._within_days, today=now.date())
        except Exception:
            # A failed check can be retried on the next poll.
            self._finish_claim("daily", day, owner, success=False)
            raise
        self._finish_claim("daily", day, owner, success=True)
        return True

    def check_accepted_rules(self) -> int:
        """Run supported daily or weekly rules only after the user has accepted them."""
        from openjarvis.learning.repetition import RepetitionStore, schedule_parts

        now = self._clock()
        if now.tzinfo is None:
            now = now.astimezone()
        if not self._permitted(now):
            return 0
        with RepetitionStore(self._db_path) as store:
            rules = store.list_rules(status="accepted")
        delivered = 0
        for rule in rules:
            if not (rule.confirmed and rule.supports_reminder() and rule.decided_at):
                continue
            hour, minute, weekday = schedule_parts(rule.suggested_schedule)
            if weekday is not None and (now.weekday() + 1) % 7 != weekday:
                continue
            scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if now < scheduled:
                continue
            frequency = "weekly" if weekday is not None else "daily"
            decided = datetime.fromisoformat(rule.decided_at)
            if decided.tzinfo is None:
                decided = decided.replace(tzinfo=timezone.utc)
            if decided > scheduled:
                continue
            day = now.date().isoformat()
            job = f"rule:{rule.id}"
            owner = self._claim(job, day, now)
            if owner is None:
                continue
            if rule.supports_brief_reminder():
                digest = ReminderDigest(
                    subject="Friday: Your morning brief",
                    body=(
                        f"You asked for a {frequency} reminder "
                        "to check your morning brief."
                    ),
                )
            else:
                item_type = rule.action_key.removeprefix("item:create:")
                digest = ReminderDigest(
                    subject=f"Friday: Review your {item_type} items",
                    body=(
                        f"You asked for a {frequency} reminder to review your "
                        f"{item_type} items."
                    ),
                )
            try:
                # Approval may have been withdrawn after the initial list read.
                current = self._clock()
                if current.date() != now.date() or not self._permitted(current, rule):
                    self._finish_claim(job, day, owner, success=False)
                    continue
                with WebNotificationStore(self._db_path) as web_store:
                    confirmed = self._send_once(job, day, digest, web_store, force=True)
            except Exception:
                self._finish_claim(job, day, owner, success=False)
                logger.exception("Friday learned reminder failed")
                continue
            self._finish_claim(job, day, owner, success=True)
            delivered += int(confirmed)
        return delivered

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:
                logger.exception("Friday reminder check failed")
            try:
                self.check_accepted_rules()
            except Exception:
                logger.exception("Friday learned reminder check failed")
            self._stop.wait(self._poll_interval)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="friday-reminders", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            if self._thread.is_alive():
                logger.warning(
                    "Friday reminder check is still finishing during shutdown"
                )
            else:
                self._thread = None
