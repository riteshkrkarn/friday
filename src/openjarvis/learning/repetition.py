"""Detect repeated habits and propose rules that require confirmation."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from openjarvis.core.friday_prompts import load_prompt
from openjarvis.core.paths import get_config_dir
from openjarvis.learning.assistance import preferences

DEFAULT_REPEAT_THRESHOLD = 3
RULE_STATUSES = ("proposed", "accepted", "rejected")
ITEM_REMINDER_TYPES = ("hackathon", "project", "task", "achievement")


DEFAULT_SCHEDULE = "0 9 * * *"
WEEKDAYS = (
    "Sunday",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
)


def schedule_parts(value: str):
    """Only one local time, either daily or on one weekday."""
    match = re.fullmatch(
        r"([0-9]|[1-5][0-9]) ([0-9]|1[0-9]|2[0-3]) \* \* ([0-6]|\*)", value
    )
    if not match:
        return None
    minute, hour, day = match.groups()
    return int(hour), int(minute), None if day == "*" else int(day)


def schedule_label(value: str) -> str:
    parts = schedule_parts(value)
    if not parts:
        raise ValueError("Choose a daily or weekly reminder time")
    hour, minute, day = parts
    period = "daily" if day is None else "every " + WEEKDAYS[day]
    return f"{period} at {hour:02}:{minute:02}"


def item_reminder_proposal(item_type: str, schedule: str = DEFAULT_SCHEDULE) -> str:
    if schedule != DEFAULT_SCHEDULE:
        return (
            f"Would you like a reminder {schedule_label(schedule)} "
            f"to review your {item_type} items?"
        )
    return (
        f"You've saved three {item_type} items. Would you like a "
        f"daily 9:00 AM reminder to review your {item_type} items?"
    )


def brief_reminder_proposal(schedule: str = DEFAULT_SCHEDULE) -> str:
    if schedule != DEFAULT_SCHEDULE:
        return (
            f"Would you like a reminder {schedule_label(schedule)} "
            "to check your morning brief?"
        )
    return (
        "You've asked for a morning brief three times. Would you like a "
        "daily 9:00 AM reminder to check your morning brief?"
    )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class ProposedRule:
    """A rule or shortcut proposed after repeated user behavior."""

    id: str
    action_key: str
    label: str
    proposal_text: str
    suggested_schedule: str = ""
    count: int = 0
    status: str = "proposed"  # proposed | accepted | rejected
    confirmed: bool = False
    created_at: str = ""
    decided_at: Optional[str] = None

    def supports_item_reminder(self) -> bool:
        prefix = "item:create:"
        item_type = self.action_key.removeprefix(prefix)
        return (
            self.action_key.startswith(prefix)
            and item_type in ITEM_REMINDER_TYPES
            and schedule_parts(self.suggested_schedule) is not None
            and self.proposal_text
            == item_reminder_proposal(item_type, self.suggested_schedule)
        )

    def supports_brief_reminder(self) -> bool:
        return (
            self.action_key == "chat:morning_brief"
            and schedule_parts(self.suggested_schedule) is not None
            and self.proposal_text == brief_reminder_proposal(self.suggested_schedule)
        )

    def supports_reminder(self) -> bool:
        return self.supports_item_reminder() or self.supports_brief_reminder()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "action_key": self.action_key,
            "label": self.label,
            "proposal_text": self.proposal_text,
            "suggested_schedule": self.suggested_schedule,
            "count": self.count,
            "status": self.status,
            "confirmed": self.confirmed,
            "created_at": self.created_at,
            "decided_at": self.decided_at,
            "supported": self.supports_reminder(),
        }

    @classmethod
    def from_row(cls, row: tuple) -> ProposedRule:
        (
            id_,
            action_key,
            label,
            proposal_text,
            suggested_schedule,
            count,
            status,
            confirmed,
            created_at,
            decided_at,
        ) = row
        return cls(
            id=id_,
            action_key=action_key,
            label=label,
            proposal_text=proposal_text,
            suggested_schedule=suggested_schedule or "",
            count=int(count),
            status=status,
            confirmed=bool(confirmed),
            created_at=created_at or "",
            decided_at=decided_at,
        )


class RepetitionStore:
    """SQLite store for tracking repeated actions and confirmation-gated rules."""

    def __init__(self, db_path: str = "") -> None:
        if not db_path:
            db_path = str(get_config_dir() / "items.db")
        self._db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._create_tables()
        self._conn.commit()

    def _create_tables(self) -> None:
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS counted_requests (token TEXT PRIMARY KEY)"
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS repetition_events (
                action_key TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                last_seen TEXT NOT NULL,
                metadata TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS learned_rules (
                id TEXT PRIMARY KEY,
                action_key TEXT NOT NULL,
                label TEXT NOT NULL,
                proposal_text TEXT NOT NULL,
                suggested_schedule TEXT NOT NULL DEFAULT '',
                count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'proposed',
                confirmed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                decided_at TEXT
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_learned_rules_key "
            "ON learned_rules(action_key)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_learned_rules_status "
            "ON learned_rules(status)"
        )

    def record_event(
        self, action_key: str, label: str, *, operation=None, **options
    ) -> Optional[ProposedRule]:
        """Count distinct requests and create at most one proposal per action."""
        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            self.recorded = False
            if not preferences(self._conn).learning:
                return None
            if operation is not None:
                payload = json.dumps([action_key, operation], ensure_ascii=False)
                token = hashlib.sha256(payload.encode()).hexdigest()
                added = self._conn.execute(
                    "INSERT OR IGNORE INTO counted_requests VALUES (?)", (token,)
                )
                if not added.rowcount:
                    return None
            result = self._record_event(action_key, label, **options)
            self.recorded = True
            return result

    def _recent_days(self, key: str, today: date) -> list[date]:
        """Keep only event dates, never the item's title or chat text."""
        self._conn.execute("""CREATE TABLE IF NOT EXISTS routine_days(
            action_key TEXT, day TEXT, hits INTEGER, PRIMARY KEY(action_key,day))""")
        cutoff = (today - timedelta(days=29)).isoformat()
        self._conn.execute("DELETE FROM routine_days WHERE day < ?", (cutoff,))
        self._conn.execute(
            """INSERT INTO routine_days VALUES(?,?,1)
               ON CONFLICT(action_key,day) DO UPDATE SET hits=MIN(3,hits+1)""",
            (key, today.isoformat()),
        )
        rows = self._conn.execute(
            """SELECT day,hits FROM routine_days
               WHERE action_key=? AND day<=? ORDER BY day DESC LIMIT 3""",
            (key, today.isoformat()),
        )
        return [date.fromisoformat(day) for day, count in rows for _ in range(count)][
            :3
        ]

    def _record_event(
        self,
        action_key: str,
        label: str,
        *,
        weekday: Optional[str] = None,
        suggested_schedule: str = "",
        proposal_text: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        threshold: int = DEFAULT_REPEAT_THRESHOLD,
    ) -> Optional[ProposedRule]:
        """Record a user action; return a newly proposed rule once threshold is met.

        Never activates or executes a rule without explicit user confirmation.
        """
        key = action_key.strip().lower()
        clean_label = label.strip()
        if not key or not clean_label:
            raise ValueError("action_key and label must not be empty")

        now = _utc_now_iso()
        meta_json = json.dumps(metadata or {})
        self._conn.execute(
            """
            INSERT INTO repetition_events
                (action_key, label, count, last_seen, metadata)
            VALUES (?, ?, 1, ?, ?)
            ON CONFLICT(action_key) DO UPDATE SET
                label = excluded.label,
                count = repetition_events.count + 1,
                last_seen = excluded.last_seen,
                metadata = excluded.metadata
            """,
            (key, clean_label, now, meta_json),
        )

        cur = self._conn.execute(
            "SELECT count FROM repetition_events WHERE action_key = ?",
            (key,),
        )
        count = int(cur.fetchone()[0])

        built_in = (
            suggested_schedule == DEFAULT_SCHEDULE
            and proposal_text
            and threshold == DEFAULT_REPEAT_THRESHOLD
            and (key == "chat:morning_brief" or key.startswith("item:create:"))
        )
        if built_in:
            today = datetime.fromisoformat(now).astimezone().date()
            days = self._recent_days(key, today)
            count = len(days)
            if len(set(days)) == 3 and len({d.weekday() for d in days}) == 1:
                suggested_schedule = f"0 9 * * {(today.weekday()+1)%7}"
                proposal_text = (
                    brief_reminder_proposal(suggested_schedule)
                    if key == "chat:morning_brief"
                    else item_reminder_proposal(
                        key.removeprefix("item:create:"), suggested_schedule
                    )
                )

        if count < max(1, threshold):
            return None

        if built_in:
            # A stale unanswered prompt may be replaced with fresh evidence.
            # Refusals and approvals are durable regardless of age.
            cutoff = (datetime.fromisoformat(now) - timedelta(days=30)).isoformat()
            self._conn.execute(
                """DELETE FROM learned_rules WHERE action_key=? AND status='proposed'
                   AND julianday(created_at) < julianday(?)""",
                (key, cutoff),
            )

        # Do not duplicate if a rule already exists for this action_key
        existing = self._conn.execute(
            "SELECT id FROM learned_rules WHERE action_key = ? LIMIT 1",
            (key,),
        ).fetchone()
        if existing is not None:
            return None

        when = f" on {weekday}" if weekday else ""
        proposal = proposal_text.strip() or load_prompt(
            "repetition_proposal",
            fallback=(
                "You often {label}{when} ({count} times). "
                "Want to set up a reminder or shortcut for this?"
            ),
            label=clean_label,
            when=when,
            count=count,
        )
        rule = ProposedRule(
            id=uuid.uuid4().hex[:12],
            action_key=key,
            label=clean_label,
            proposal_text=proposal,
            suggested_schedule=suggested_schedule,
            count=count,
            status="proposed",
            confirmed=False,
            created_at=now,
            decided_at=None,
        )
        self._conn.execute(
            """
            INSERT INTO learned_rules
                (id, action_key, label, proposal_text, suggested_schedule, count,
                 status, confirmed, created_at, decided_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rule.id,
                rule.action_key,
                rule.label,
                rule.proposal_text,
                rule.suggested_schedule,
                rule.count,
                rule.status,
                int(rule.confirmed),
                rule.created_at,
                rule.decided_at,
            ),
        )
        return rule

    def get_rule(self, rule_id: str) -> Optional[ProposedRule]:
        cur = self._conn.execute(
            """
            SELECT id, action_key, label, proposal_text, suggested_schedule,
                   count, status, confirmed, created_at, decided_at
            FROM learned_rules
            WHERE id = ?
            """,
            (rule_id,),
        )
        row = cur.fetchone()
        return ProposedRule.from_row(row) if row else None

    def list_rules(self, *, status: Optional[str] = None) -> List[ProposedRule]:
        if status is not None:
            norm = status.strip().lower()
            if norm not in RULE_STATUSES:
                raise ValueError(
                    f"Invalid status {status!r}. Choose from {', '.join(RULE_STATUSES)}"
                )
            cur = self._conn.execute(
                """
                SELECT id, action_key, label, proposal_text, suggested_schedule,
                       count, status, confirmed, created_at, decided_at
                FROM learned_rules
                WHERE status = ?
                ORDER BY created_at DESC
                """,
                (norm,),
            )
        else:
            cur = self._conn.execute(
                """
                SELECT id, action_key, label, proposal_text, suggested_schedule,
                       count, status, confirmed, created_at, decided_at
                FROM learned_rules
                ORDER BY created_at DESC
                """
            )
        return [ProposedRule.from_row(row) for row in cur.fetchall()]

    def decide_rule(
        self, rule_id: str, decision: str, *, version=None, **changes
    ) -> Optional[ProposedRule]:
        """Do not let a delayed decision silently override a newer one."""
        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            return self._decide_rule(rule_id, decision, version=version, **changes)

    def _decide_rule(
        self,
        rule_id: str,
        decision: str,
        *,
        version: Optional[str] = None,
        updated_prompt: Optional[str] = None,
        updated_schedule: Optional[str] = None,
    ) -> Optional[ProposedRule]:
        """Apply user confirmation: accept, change (edit+accept), or reject."""
        existing = self.get_rule(rule_id)
        if existing is None:
            return None

        dec = decision.strip().lower()
        if dec not in ("accept", "change", "reject"):
            raise ValueError(
                f"Invalid decision {decision!r}. Choose accept, change or reject."
            )

        now = _utc_now_iso()
        if dec == "reject":
            new_status = "rejected"
            confirmed = False
            new_prompt = existing.proposal_text
            new_schedule = existing.suggested_schedule
        else:
            new_status = "accepted"
            confirmed = True
            new_prompt = (
                updated_prompt.strip()
                if updated_prompt and updated_prompt.strip()
                else existing.proposal_text
            )
            new_schedule = (
                updated_schedule.strip()
                if updated_schedule is not None
                else existing.suggested_schedule
            )

            if existing.supports_reminder() and updated_schedule is not None:
                if dec != "change" or updated_prompt is not None:
                    raise ValueError("Use change with only the new schedule")
                if existing.supports_brief_reminder():
                    new_prompt = brief_reminder_proposal(new_schedule)
                else:
                    kind = existing.action_key.removeprefix("item:create:")
                    new_prompt = item_reminder_proposal(kind, new_schedule)

        if (
            existing.status,
            existing.confirmed,
            existing.proposal_text,
            existing.suggested_schedule,
        ) == (new_status, confirmed, new_prompt, new_schedule):
            return existing
        if version is not None and version != (
            existing.decided_at or existing.created_at
        ):
            from openjarvis.tools.item_store import IdempotencyConflict

            raise IdempotencyConflict("This routine has changed. Review it again.")
        self._conn.execute(
            """
            UPDATE learned_rules
            SET proposal_text = ?, suggested_schedule = ?, status = ?,
                confirmed = ?, decided_at = ?
            WHERE id = ?
            """,
            (new_prompt, new_schedule, new_status, int(confirmed), now, rule_id),
        )
        return self.get_rule(rule_id)

    def can_execute_rule(self, rule_id: str) -> bool:
        """Return True only when the user has explicitly accepted/confirmed the rule."""
        rule = self.get_rule(rule_id)
        return rule is not None and rule.status == "accepted" and rule.confirmed

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> RepetitionStore:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


def track_chat_request(
    text: str, *, db_path: str = "", request_id=None, conversation_id=None
) -> Optional[ProposedRule]:
    """Track explicit brief requests without storing arbitrary chat contents."""
    from openjarvis.agents.daily import reports_for

    if "morning_brief" not in reports_for(text):
        return None
    with RepetitionStore(db_path) as store:
        return store.record_event(
            "chat:morning_brief",
            "check your morning brief",
            suggested_schedule="0 9 * * *",
            proposal_text=brief_reminder_proposal(),
            operation=[conversation_id, request_id] if request_id else None,
        )
