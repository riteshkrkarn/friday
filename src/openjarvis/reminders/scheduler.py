"""Run Friday's reminder check once per local day while the server is running."""

from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from openjarvis.core.paths import get_config_dir
from openjarvis.reminders.service import run_daily_reminders

logger = logging.getLogger(__name__)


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
        self._run = run or run_daily_reminders
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def check(self) -> bool:
        """Run today's check once after its scheduled time; return whether run."""
        now = self._clock()
        if (now.hour, now.minute) < (self._hour, self._minute):
            return False
        day = now.date().isoformat()
        Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._db_path, timeout=10) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS reminder_runs (day TEXT PRIMARY KEY)"
            )
            claimed = conn.execute(
                "INSERT OR IGNORE INTO reminder_runs(day) VALUES (?)", (day,)
            ).rowcount
        if not claimed:
            return False
        try:
            self._run(within_days=self._within_days, today=now.date())
        except Exception:
            # A failed check can be retried on the next poll.
            with sqlite3.connect(self._db_path, timeout=10) as conn:
                conn.execute("DELETE FROM reminder_runs WHERE day = ?", (day,))
            raise
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:
                logger.exception("Friday reminder check failed")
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
