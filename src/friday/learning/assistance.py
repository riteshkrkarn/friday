"""Local controls for observed habits, suggestions and scheduled reminders."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import asdict, dataclass, replace
from datetime import datetime


class PreferenceConflict(ValueError):
    """Another client has already changed these settings."""


@dataclass(frozen=True)
class Assistance:
    learning: bool = True
    suggestions: bool = True
    deadlines: bool = True
    portfolio: bool = True
    routines: bool = True
    pause_reminders: bool = False
    quiet_start: str = ""
    quiet_end: str = ""
    horizon_days: int = 2
    version: int = 0

    def __post_init__(self):
        for key in (
            "learning",
            "suggestions",
            "deadlines",
            "portfolio",
            "routines",
            "pause_reminders",
        ):
            if type(getattr(self, key)) is not bool:
                raise ValueError(f"{key} must be true or false")
        if type(self.horizon_days) is not int or not 0 <= self.horizon_days <= 14:
            raise ValueError("Choose a deadline window of 0 to 14 days")
        if (self.quiet_start, self.quiet_end) != ("", ""):
            for value in (self.quiet_start, self.quiet_end):
                if not isinstance(value, str) or not re.fullmatch(
                    r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value
                ):
                    raise ValueError("Set both quiet times in 24-hour HH:MM format")
            if self.quiet_start == self.quiet_end:
                raise ValueError("Quiet times must differ")

    def quiet(self, now: datetime) -> bool:
        start, end = self.quiet_start, self.quiet_end
        if not start:
            return False
        at = now.strftime("%H:%M")
        if start < end:
            return start <= at < end
        return at >= start or at < end


def preferences(db: sqlite3.Connection) -> Assistance:
    db.execute("""CREATE TABLE IF NOT EXISTS assistance_settings(
        id INTEGER PRIMARY KEY CHECK(id=1), settings TEXT NOT NULL)""")
    row = db.execute("SELECT settings FROM assistance_settings WHERE id=1").fetchone()
    return Assistance(**json.loads(row[0])) if row else Assistance()


def update_preferences(db: sqlite3.Connection, version: int, **changes) -> Assistance:
    if not changes or set(changes) - set(Assistance.__dataclass_fields__):
        raise ValueError("Specify known assistance settings")
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = preferences(db)
        if type(version) is not int or current.version != version:
            raise PreferenceConflict("Settings changed. Reload before saving.")
        result = replace(current, **changes, version=version + 1)
        db.execute(
            "INSERT OR REPLACE INTO assistance_settings VALUES(1,?)",
            (json.dumps(asdict(result)),),
        )
        return result
