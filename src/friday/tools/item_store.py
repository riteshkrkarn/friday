"""ItemStore — SQLite-backed store for Friday personal items.

Tracks hackathons, projects, tasks, and achievements with deadlines,
status, notes, and resume/portfolio update flags.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from friday.core.paths import get_config_dir

ITEM_TYPES = ("hackathon", "project", "task", "achievement")
ITEM_STATUSES = ("open", "in_progress", "done", "archived")

# Reloading this module must not invalidate default arguments on existing
# ItemStore classes held by routes or plugins.
if "_UNSET" not in globals():
    _UNSET: Any = object()

logger = logging.getLogger(__name__)


if "IdempotencyConflict" not in globals():
    class IdempotencyConflict(ValueError):
        """A request key was reused for different item data."""

if "IdempotencyResultGone" not in globals():
    class IdempotencyResultGone(ValueError):
        """The item created by an earlier request has since been deleted."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_choice(value: str, allowed: tuple[str, ...], label: str) -> str:
    normalized = value.strip().lower()
    if normalized not in allowed:
        raise ValueError(
            f"Invalid {label} {value!r}; expected one of {', '.join(allowed)}"
        )
    return normalized


def _normalize_due_date(value: Optional[str]) -> Optional[str]:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Due date must be a date in YYYY-MM-DD format")
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError("Due date must be a valid date in YYYY-MM-DD format") from exc
    if parsed.isoformat() != cleaned:
        raise ValueError("Due date must be a date in YYYY-MM-DD format")
    return cleaned


@dataclass
class Item:
    """A tracked Friday item (hackathon, project, task, or achievement)."""

    id: str
    title: str
    item_type: str
    due_date: Optional[str] = None
    status: str = "open"
    needs_update: bool = False
    notes: str = ""
    created_at: str = ""
    updated_at: str = ""
    _idempotency_reused: bool = field(default=False, repr=False, compare=False)
    _capture_extractor: Optional[str] = field(default=None, repr=False, compare=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "item_type": self.item_type,
            "due_date": self.due_date,
            "status": self.status,
            "needs_update": self.needs_update,
            "notes": self.notes,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_row(cls, row: tuple) -> Item:
        (
            id_,
            title,
            item_type,
            due_date,
            status,
            needs_update,
            notes,
            created_at,
            updated_at,
        ) = row
        return cls(
            id=id_,
            title=title,
            item_type=item_type,
            due_date=due_date,
            status=status,
            needs_update=bool(needs_update),
            notes=notes or "",
            created_at=created_at or "",
            updated_at=updated_at or "",
        )


class ItemStore:
    """SQLite store for Friday hackathons, projects, tasks, and achievements."""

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
            """
            CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                item_type TEXT NOT NULL,
                due_date TEXT,
                status TEXT NOT NULL DEFAULT 'open',
                needs_update INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_type ON items(item_type)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_status ON items(status)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_due_date ON items(due_date)"
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS item_create_requests (
                request_key TEXT PRIMARY KEY,
                fingerprint TEXT NOT NULL,
                result_json TEXT NOT NULL
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS capture_request_extractors (
                request_key TEXT PRIMARY KEY,
                extractor TEXT NOT NULL
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_item_request_attempts (
                request_scope TEXT PRIMARY KEY,
                first_attempt TEXT NOT NULL
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_request_action_state (
                request_scope TEXT PRIMARY KEY,
                has_action INTEGER NOT NULL
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_research_checkpoints (
                request_scope TEXT NOT NULL,
                request_fingerprint TEXT NOT NULL,
                call_fingerprint TEXT NOT NULL,
                attempt TEXT NOT NULL,
                content TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY (request_scope, request_fingerprint, call_fingerprint)
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_active_attempts (
                request_scope TEXT PRIMARY KEY,
                attempt TEXT NOT NULL
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_request_contexts (
                request_scope TEXT PRIMARY KEY,
                context_key TEXT NOT NULL
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_research_arguments (
                request_scope TEXT NOT NULL,
                request_fingerprint TEXT NOT NULL,
                call_fingerprint TEXT NOT NULL,
                arguments TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY (request_scope, request_fingerprint, call_fingerprint)
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_action_receipts (
                request_scope TEXT NOT NULL,
                request_fingerprint TEXT NOT NULL,
                attempt TEXT NOT NULL,
                action TEXT NOT NULL,
                item_id TEXT NOT NULL,
                status TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY (request_scope, request_fingerprint, action, item_id, status)
            )"""
        )
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_failed_research (
                request_scope TEXT NOT NULL,
                request_fingerprint TEXT NOT NULL,
                call_fingerprint TEXT NOT NULL,
                attempt TEXT NOT NULL,
                arguments TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY (request_scope, request_fingerprint, call_fingerprint)
            )"""
        )

        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS chat_workflow_steps (
                step_id TEXT PRIMARY KEY,
                request_scope TEXT NOT NULL,
                request_fingerprint TEXT NOT NULL,
                attempt TEXT NOT NULL,
                tool TEXT NOT NULL,
                is_action INTEGER NOT NULL,
                outcome TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )"""
        )
        self._conn.execute("CREATE INDEX IF NOT EXISTS workflow_scope ON chat_workflow_steps(request_scope)")
        self._conn.execute("CREATE INDEX IF NOT EXISTS workflow_expiry ON chat_workflow_steps(expires_at)")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS item_change_receipts (
                request_key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
                result_version TEXT
            )"""
        )

    def start_workflow_step(self, scope: str, attempt: str, request: str,
                            tool: str, is_action: bool) -> str | None:
        """Record uncertainty before dispatch. Never store arguments or raw tool output."""
        now = datetime.now(timezone.utc)
        step = uuid.uuid4().hex
        label = tool if re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{0,63}", tool) else "integration"
        with self._conn:
            self._conn.execute("DELETE FROM chat_workflow_steps WHERE expires_at <= ?", (now.isoformat(),))
            cursor = self._conn.execute(
                """INSERT INTO chat_workflow_steps
                   SELECT ?, ?, ?, ?, ?, ?, 'unknown', ?
                   WHERE EXISTS (SELECT 1 FROM chat_active_attempts WHERE request_scope=? AND attempt=?)
                     AND (SELECT count(*) FROM chat_workflow_steps
                          WHERE request_scope=? AND is_action=?) < 64""",
                (step, scope, request, attempt, label, int(is_action),
                 (now + timedelta(hours=24)).isoformat(), scope, attempt, scope, int(is_action)),
            )
            return step if cursor.rowcount else None

    def finish_workflow_step(self, step: str, outcome: str) -> None:
        if outcome not in ("success", "failure", "unknown"):
            raise ValueError("Invalid workflow outcome")
        with self._conn:
            self._conn.execute(
                """UPDATE chat_workflow_steps SET outcome=? WHERE step_id=? AND outcome='unknown'
                   AND EXISTS (SELECT 1 FROM chat_active_attempts a
                               WHERE a.request_scope=chat_workflow_steps.request_scope
                                 AND a.attempt=chat_workflow_steps.attempt)""", (outcome, step),
            )

    def prior_workflow_steps(self, scope: str, attempt: str, request: str) -> list[tuple[str, bool, str]]:
        rows = self._conn.execute(
            """SELECT s.tool, s.is_action, s.outcome FROM chat_workflow_steps s
               JOIN chat_active_attempts a USING(request_scope)
               WHERE s.request_scope=? AND s.request_fingerprint=? AND s.attempt!=?
                 AND a.attempt=? AND s.expires_at>? ORDER BY s.rowid""",
            (scope, request, attempt, attempt, _utc_now_iso()),
        ).fetchall()
        return [(name, bool(action), outcome) for name, action, outcome in rows]

    def save_failed_research(self, scope: str, attempt: str, request: str, call: str, arguments: str) -> bool:
        """Retain a safe call description, never the provider's raw error."""
        if not arguments or len(arguments.encode("utf-8")) > 4096:
            return False
        now = datetime.now(timezone.utc)
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            self._conn.execute("DELETE FROM chat_failed_research WHERE expires_at <= ?", (now.isoformat(),))
            owner = self._conn.execute(
                "SELECT attempt FROM chat_active_attempts WHERE request_scope = ?", (scope,),
            ).fetchone()
            count = self._conn.execute(
                "SELECT COUNT(*) FROM chat_failed_research WHERE request_scope = ?", (scope,),
            ).fetchone()[0]
            if owner is None or owner[0] != attempt or count >= 32:
                self._conn.rollback()
                return False
            self._conn.execute(
                """INSERT INTO chat_failed_research VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(request_scope, request_fingerprint, call_fingerprint)
                   DO UPDATE SET attempt = excluded.attempt, arguments = excluded.arguments,
                                 expires_at = excluded.expires_at""",
                (scope, request, call, attempt, arguments, (now + timedelta(hours=24)).isoformat()),
            )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    def get_prior_failed_research(self, scope: str, attempt: str, request: str) -> list[str]:
        now = datetime.now(timezone.utc).isoformat()
        rows = self._conn.execute(
            """SELECT f.arguments FROM chat_failed_research AS f
               JOIN chat_active_attempts AS a ON a.request_scope = f.request_scope
               WHERE f.request_scope = ? AND f.request_fingerprint = ? AND f.attempt != ?
                 AND a.attempt = ? AND f.expires_at > ? AND NOT EXISTS (
                   SELECT 1 FROM chat_research_checkpoints AS c
                   WHERE c.request_scope = f.request_scope AND c.request_fingerprint = f.request_fingerprint
                     AND c.call_fingerprint = f.call_fingerprint AND c.expires_at > ?)
               ORDER BY f.rowid ASC LIMIT 8""",
            (scope, request, attempt, attempt, now, now),
        ).fetchall()
        return [row[0] for row in rows]

    def discard_pending_lookup(self, scope: str, attempt: str, request: str, call: str) -> None:
        with self._conn:
            self._conn.execute(
                """DELETE FROM chat_failed_research WHERE request_scope=? AND attempt=?
                   AND request_fingerprint=? AND call_fingerprint=?""", (scope, attempt, request, call),
            )

    def save_chat_action_receipt(
        self, scope: str, attempt: str, request: str, action: str, item_id: str, status: str = "",
    ) -> bool:
        """Save a minimal confirmed item outcome without retaining its title or notes."""
        if (action not in {"add", "update", "delete"}
                or not re.fullmatch(r"[0-9a-f]{12}", item_id)
                or status not in {"", *ITEM_STATUSES}):
            return False
        now = datetime.now(timezone.utc)
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            self._conn.execute("DELETE FROM chat_action_receipts WHERE expires_at <= ?", (now.isoformat(),))
            owner = self._conn.execute(
                "SELECT attempt FROM chat_active_attempts WHERE request_scope = ?", (scope,),
            ).fetchone()
            count = self._conn.execute(
                "SELECT COUNT(*) FROM chat_action_receipts WHERE request_scope = ?", (scope,),
            ).fetchone()[0]
            if owner is None or owner[0] != attempt or count >= 32:
                self._conn.rollback()
                return False
            self._conn.execute(
                "INSERT OR IGNORE INTO chat_action_receipts VALUES (?, ?, ?, ?, ?, ?, ?)",
                (scope, request, attempt, action, item_id, status, (now + timedelta(hours=24)).isoformat()),
            )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    def get_prior_action_receipts(self, scope: str, attempt: str, request: str) -> list[tuple[str, str, str]]:
        rows = self._conn.execute(
            """SELECT r.action, r.item_id, r.status FROM chat_action_receipts AS r
               JOIN chat_active_attempts AS a ON a.request_scope = r.request_scope
               WHERE r.request_scope = ? AND r.request_fingerprint = ? AND r.attempt != ?
                 AND a.attempt = ? AND r.expires_at > ? ORDER BY r.rowid ASC LIMIT 32""",
            (scope, request, attempt, attempt, datetime.now(timezone.utc).isoformat()),
        ).fetchall()
        return [(row[0], row[1], row[2]) for row in rows]

    def save_research_checkpoint(
        self, scope: str, attempt: str, request: str, call: str, content: str,
        arguments: Optional[str] = None,
    ) -> bool:
        """Persist a bounded read result only while this attempt owns the request."""
        if not content or len(content.encode("utf-8")) > 32_000:
            return False
        now = datetime.now(timezone.utc)
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            self._conn.execute("DELETE FROM chat_research_checkpoints WHERE expires_at <= ?", (now.isoformat(),))
            self._conn.execute("DELETE FROM chat_research_arguments WHERE expires_at <= ?", (now.isoformat(),))
            owner = self._conn.execute(
                """SELECT a.first_attempt, b.attempt FROM chat_item_request_attempts AS a
                   JOIN chat_active_attempts AS b ON b.request_scope = a.request_scope
                   WHERE a.request_scope = ?""", (scope,),
            ).fetchone()
            # A retry may complete new read-only research after a prior action.
            # Only the latest attempt may save it; the first-attempt action
            # owner remains relevant to writes, not to successful reads.
            if owner is None or owner[1] != attempt:
                self._conn.rollback()
                return False
            count = self._conn.execute(
                "SELECT COUNT(*) FROM chat_research_checkpoints WHERE request_scope = ?", (scope,),
            ).fetchone()[0]
            if count >= 32:
                self._conn.rollback()
                return False
            self._conn.execute(
                "INSERT OR IGNORE INTO chat_research_checkpoints VALUES (?, ?, ?, ?, ?, ?)",
                (scope, request, call, attempt, content, (now + timedelta(hours=24)).isoformat()),
            )
            if arguments and len(arguments.encode("utf-8")) <= 4096:
                self._conn.execute(
                    """DELETE FROM chat_failed_research WHERE request_scope=? AND
                       request_fingerprint=? AND call_fingerprint=?""", (scope, request, call),
                )
                self._conn.execute(
                    "INSERT OR IGNORE INTO chat_research_arguments VALUES (?, ?, ?, ?, ?)",
                    (scope, request, call, arguments, (now + timedelta(hours=24)).isoformat()),
                )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    def get_research_checkpoint(
        self, scope: str, attempt: str, request: str, call: str,
    ) -> Optional[str]:
        """Return a prior attempt's unexpired result to the current owner only."""
        row = self._conn.execute(
            """SELECT c.content FROM chat_research_checkpoints AS c
               JOIN chat_active_attempts AS a ON a.request_scope = c.request_scope
               WHERE c.request_scope = ? AND c.request_fingerprint = ?
                 AND c.call_fingerprint = ? AND c.attempt != ? AND a.attempt = ?
                 AND c.expires_at > ?""",
            (scope, request, call, attempt, attempt, datetime.now(timezone.utc).isoformat()),
        ).fetchone()
        return row[0] if row else None

    def get_prior_research_excerpts(self, scope: str, attempt: str, request: str) -> list[str]:
        """Return a few eligible findings for reporting if a retry fails early."""
        rows = self._conn.execute(
            """SELECT c.content FROM chat_research_checkpoints AS c
               JOIN chat_active_attempts AS a ON a.request_scope = c.request_scope
               WHERE c.request_scope = ? AND c.request_fingerprint = ?
                 AND c.attempt != ? AND a.attempt = ? AND c.expires_at > ?
               ORDER BY c.rowid ASC LIMIT 2""",
            (scope, request, attempt, attempt, datetime.now(timezone.utc).isoformat()),
        ).fetchall()
        return [row[0] for row in rows]

    def get_prior_research_arguments(self, scope: str, attempt: str, request: str) -> list[str]:
        """Find replayable call arguments owned by this attempt and request."""
        now = datetime.now(timezone.utc).isoformat()
        rows = self._conn.execute(
            """SELECT p.arguments FROM chat_research_arguments AS p
               JOIN chat_research_checkpoints AS c USING (request_scope, request_fingerprint, call_fingerprint)
               JOIN chat_active_attempts AS a ON a.request_scope = c.request_scope
               WHERE c.request_scope = ? AND c.request_fingerprint = ? AND c.attempt != ?
                 AND a.attempt = ? AND c.expires_at > ? AND p.expires_at > ?
               ORDER BY c.rowid ASC LIMIT 8""",
            (scope, request, attempt, attempt, now, now),
        ).fetchall()
        return [row[0] for row in rows]

    def migrate_research_fingerprint(self, scope: str, attempt: str, old: str, new: str) -> None:
        """Preserve same-model checkpoints written before model-independent keys."""
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            owner = self._conn.execute(
                "SELECT attempt FROM chat_active_attempts WHERE request_scope = ?", (scope,),
            ).fetchone()
            if owner is None or owner[0] != attempt:
                self._conn.rollback()
                return
            for table in ("chat_research_checkpoints", "chat_research_arguments"):
                self._conn.execute(
                    f"UPDATE OR IGNORE {table} SET request_fingerprint = ? "
                    "WHERE request_scope = ? AND request_fingerprint = ?",
                    (new, scope, old),
                )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def begin_chat_attempt(self, request_scope: str, attempt: str) -> bool:
        """Record the first attempt atomically; return whether this is a retry."""
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            owner = self._conn.execute(
                "SELECT first_attempt FROM chat_item_request_attempts WHERE request_scope = ?",
                (request_scope,),
            ).fetchone()
            if owner is None:
                self._conn.execute(
                    "INSERT INTO chat_item_request_attempts (request_scope, first_attempt) VALUES (?, ?)",
                    (request_scope, attempt),
                )
                self._conn.execute(
                    "INSERT INTO chat_request_action_state (request_scope, has_action) VALUES (?, 0)",
                    (request_scope,),
                )
            elif owner[0] != attempt:
                state = self._conn.execute(
                    "SELECT has_action FROM chat_request_action_state WHERE request_scope = ?",
                    (request_scope,),
                ).fetchone()
                if state is not None and not state[0]:
                    self._conn.execute(
                        "UPDATE chat_item_request_attempts SET first_attempt = ? WHERE request_scope = ?",
                        (attempt, request_scope),
                    )
                    owner = None
            self._conn.execute(
                """INSERT INTO chat_active_attempts (request_scope, attempt) VALUES (?, ?)
                   ON CONFLICT(request_scope) DO UPDATE SET attempt = excluded.attempt""",
                (request_scope, attempt),
            )
            self._conn.commit()
            return owner is not None and owner[0] != attempt
        except Exception:
            self._conn.rollback()
            raise

    def bind_chat_context(self, scope: str, attempt: str, context_key: str) -> bool:
        """Bind an operation to its original time context, without storing its text."""
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            owner = self._conn.execute(
                "SELECT attempt FROM chat_active_attempts WHERE request_scope = ?", (scope,),
            ).fetchone()
            if owner is None or owner[0] != attempt:
                self._conn.rollback()
                return False
            prior = self._conn.execute(
                "SELECT context_key FROM chat_request_contexts WHERE request_scope = ?", (scope,),
            ).fetchone()
            if prior is None:
                self._conn.execute(
                    "INSERT INTO chat_request_contexts (request_scope, context_key) VALUES (?, ?)",
                    (scope, context_key),
                )
            self._conn.commit()
            return prior is None or prior[0] == context_key
        except Exception:
            self._conn.rollback()
            raise

    def owns_chat_action(self, request_scope: str, attempt: str) -> bool:
        """Check ownership while holding the selection or action lock."""
        owner = self._conn.execute(
            """SELECT a.first_attempt, b.attempt FROM chat_item_request_attempts AS a
               LEFT JOIN chat_active_attempts AS b ON b.request_scope = a.request_scope
               WHERE a.request_scope = ?""",
            (request_scope,),
        ).fetchone()
        return owner is not None and owner[0] == attempt and owner[1] in (None, attempt)

    def mark_chat_action(self, request_scope: str, attempt: str) -> bool:
        """Record possible side effects before execution, if this attempt owns the request."""
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            if not self.owns_chat_action(request_scope, attempt):
                self._conn.rollback()
                return False
            self._conn.execute(
                "INSERT INTO chat_request_action_state (request_scope, has_action) VALUES (?, 1) "
                "ON CONFLICT(request_scope) DO UPDATE SET has_action = 1",
                (request_scope,),
            )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    def matches_creation(self, key: str, receipt: dict) -> bool:
        """Check the original keyed creation and the item's current state."""
        row = self._conn.execute(
            "SELECT result_json FROM item_create_requests WHERE request_key = ?",
            (key,),
        ).fetchone()
        if not row or json.loads(row[0]) != receipt:
            return False
        current = self.get_item(receipt["id"])
        return current is not None and current.to_dict() == receipt

    def get_captured_item(self, key: str, fingerprint: str) -> Optional[Item]:
        """Retrieve the original keyed capture without invoking extraction again."""
        row = self._conn.execute(
            """SELECT r.fingerprint, r.result_json, e.extractor
               FROM item_create_requests r
               LEFT JOIN capture_request_extractors e ON e.request_key = r.request_key
               WHERE r.request_key = ?""",
            (key,),
        ).fetchone()
        if row is None:
            return None
        if row[0] != fingerprint:
            raise IdempotencyConflict("Idempotency key has already been used for different capture text")
        item = Item(**json.loads(row[1]))
        if self.get_item(item.id) is None:
            raise IdempotencyResultGone("The item created by this request was subsequently deleted")
        item._idempotency_reused = True
        item._capture_extractor = row[2]
        return item

    def add_item(
        self,
        title: str,
        item_type: str,
        *,
        due_date: Optional[str] = None,
        status: str = "open",
        needs_update: Optional[bool] = None,
        notes: str = "",
        idempotency_key: Optional[str] = None,
        legacy_idempotency_key: Optional[str] = None,
        request_scope: Optional[str] = None,
        request_attempt: Optional[str] = None,
        idempotency_fingerprint: Optional[str] = None,
        capture_extractor: Optional[str] = None,
    ) -> Item:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Item title must not be empty")
        norm_type = _validate_choice(item_type, ITEM_TYPES, "item_type")
        norm_status = _validate_choice(status, ITEM_STATUSES, "status")
        if needs_update is None:
            # Achievements and completed projects default to needing a resume/portfolio update.
            needs_update = norm_type == "achievement" or (
                norm_type == "project" and norm_status == "done"
            )
        now = _utc_now_iso()
        item = Item(
            id=uuid.uuid4().hex[:12],
            title=clean_title,
            item_type=norm_type,
            due_date=_normalize_due_date(due_date),
            status=norm_status,
            needs_update=bool(needs_update),
            notes=notes.strip() if notes else "",
            created_at=now,
            updated_at=now,
        )
        key = (idempotency_key or "").strip()
        if idempotency_key is not None and (not key or len(key) > 256):
            raise ValueError("Idempotency key must contain 1 to 256 characters")
        legacy_key = (legacy_idempotency_key or "").strip()
        if legacy_idempotency_key is not None and (not legacy_key or len(legacy_key) > 256 or not key):
            raise ValueError("Legacy idempotency key requires a valid primary key")
        if (request_scope or request_attempt) and not (key and request_scope and request_attempt):
            raise ValueError("Chat item requests require a scope, attempt and idempotency key")
        if idempotency_fingerprint is not None and (
            not key or not re.fullmatch(r"[0-9a-f]{64}", idempotency_fingerprint)
        ):
            raise ValueError("A valid idempotency fingerprint requires a key")
        if capture_extractor is not None and not key:
            raise ValueError("Capture extractor requires an idempotency key")
        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    "title": item.title,
                    "item_type": item.item_type,
                    "due_date": item.due_date,
                    "status": item.status,
                    "needs_update": item.needs_update,
                    "notes": item.notes,
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()
        if idempotency_fingerprint is not None:
            fingerprint = idempotency_fingerprint
        try:
            if key:
                self._conn.execute("BEGIN IMMEDIATE")
                keys = list(dict.fromkeys([key] + ([legacy_key] if legacy_key else [])))
                matches = [self._conn.execute(
                    "SELECT fingerprint, result_json FROM item_create_requests WHERE request_key = ?",
                    (request_key,),
                ).fetchone() for request_key in keys]
                previous = next((row for row in matches if row), None)
                if request_scope and request_attempt:
                    owner = self._conn.execute(
                        """SELECT a.first_attempt, b.attempt FROM chat_item_request_attempts AS a
                           LEFT JOIN chat_active_attempts AS b ON b.request_scope = a.request_scope
                           WHERE a.request_scope = ?""",
                        (request_scope,),
                    ).fetchone()
                    if owner is None:
                        self._conn.execute(
                            "INSERT INTO chat_item_request_attempts (request_scope, first_attempt) VALUES (?, ?)",
                            (request_scope, request_attempt),
                        )
                    elif (previous is None and (owner[0] != request_attempt
                            or (owner[1] is not None and owner[1] != request_attempt))):
                        raise IdempotencyConflict("New item creation is not allowed during a retry")
                    elif (owner[0] != request_attempt and owner[1] == request_attempt
                          and len(matches) == 2 and matches[1] is not None):
                        # The second key binds the request, normalized arguments and
                        # occurrence within identical adds. A model can change call
                        # order on retry. Never rewrite the original position mapping.
                        keys, matches = keys[1:], matches[1:]
                        previous = matches[0]
                if previous:
                    if any(row and (row[0] != fingerprint or row[1] != previous[1]) for row in matches):
                        raise IdempotencyConflict(
                            "Idempotency key has already been used for different item data"
                        )
                    original = Item(**json.loads(previous[1]))
                    if self.get_item(original.id) is None:
                        raise IdempotencyResultGone(
                            "The item created by this request was subsequently deleted"
                        )
                    for request_key, row in zip(keys, matches):
                        if row is None:
                            self._conn.execute(
                                "INSERT INTO item_create_requests (request_key, fingerprint, result_json) VALUES (?, ?, ?)",
                                (request_key, previous[0], previous[1]),
                            )
                    if capture_extractor is not None:
                        row = self._conn.execute(
                            "SELECT extractor FROM capture_request_extractors WHERE request_key = ?",
                            (key,),
                        ).fetchone()
                        original._capture_extractor = row[0] if row else None
                    self._conn.commit()
                    original._idempotency_reused = True
                    return original
            self._insert_item(item)
            if key:
                for request_key in keys:
                    self._conn.execute(
                        "INSERT INTO item_create_requests (request_key, fingerprint, result_json) VALUES (?, ?, ?)",
                        (request_key, fingerprint, json.dumps(item.to_dict())),
                    )
                if capture_extractor is not None:
                    self._conn.execute(
                        "INSERT INTO capture_request_extractors (request_key, extractor) VALUES (?, ?)",
                        (key, capture_extractor),
                    )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        self._record_creation(norm_type)
        return item

    def _insert_item(self, item: Item) -> None:
        """Insert a validated item within the caller's write transaction."""
        self._conn.execute(
            """
            INSERT INTO items
                (id, title, item_type, due_date, status, needs_update, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.id, item.title, item.item_type, item.due_date, item.status,
                int(item.needs_update), item.notes, item.created_at, item.updated_at,
            ),
        )

    def _record_creation(self, norm_type: str) -> None:
        # Track a successful creation regardless of whether it came from the
        # UI, capture, Telegram, or the agent tool. Learning must never make
        # the already-committed item save fail.
        try:
            from friday.learning.repetition import (
                RepetitionStore,
                item_reminder_proposal,
            )

            with RepetitionStore(self._db_path) as repetitions:
                repetitions.record_event(
                    f"item:create:{norm_type}",
                    f"save {norm_type} items",
                    suggested_schedule="0 9 * * *",
                    proposal_text=item_reminder_proposal(norm_type),
                )
        except Exception:
            logger.exception("Could not record Friday item creation for learning")

    def get_item(self, item_id: str) -> Optional[Item]:
        cur = self._conn.execute(
            """
            SELECT id, title, item_type, due_date, status, needs_update, notes, created_at, updated_at
            FROM items
            WHERE id = ?
            """,
            (item_id,),
        )
        row = cur.fetchone()
        return Item.from_row(row) if row else None

    def find_items_with_title(self, title: str, *, limit: int = 21) -> List[Item]:
        """Find same-title items without treating SQL wildcard characters specially."""
        rows = self._conn.execute(
            """SELECT id, title, item_type, due_date, status, needs_update,
                      notes, created_at, updated_at
               FROM items WHERE title = ? COLLATE NOCASE
               ORDER BY created_at, id LIMIT ?""",
            (title, limit),
        ).fetchall()
        return [Item.from_row(row) for row in rows]

    def lock_for_selection(self) -> None:
        """Keep selection and the subsequent mutation in one write transaction."""
        self._conn.execute("BEGIN IMMEDIATE")

    @staticmethod
    def _change_identity(key, item_id, updates, version):
        if key is not None and not 1 <= len(key.strip()) <= 256:
            raise ValueError("Idempotency key must contain 1 to 256 characters")
        request = hashlib.sha256(key.strip().encode()).hexdigest() if key else None
        fingerprint = hashlib.sha256(
            json.dumps([item_id, updates, version], sort_keys=True).encode()
        ).hexdigest()
        return request, fingerprint

    def matches_completion(self, key: str, version: str, receipt: dict) -> bool:
        """Require both the committed status-only change and the same current row."""
        request, fingerprint = self._change_identity(
            key, receipt["id"], {"status": "done"}, version
        )
        row = self._conn.execute(
            "SELECT fingerprint,result_version FROM item_change_receipts "
            "WHERE request_key=?",
            (request,),
        ).fetchone()
        if not row or row[0] != fingerprint or row[1] != receipt.get("updated_at"):
            return False
        current = self.get_item(receipt["id"])
        return current is not None and current.to_dict() == receipt

    def change_once(self, item_id, updates, *, key=None, version=None):
        """Apply a PATCH or DELETE atomically. Never replay over a later edit."""
        request, fingerprint = self._change_identity(key, item_id, updates, version)
        with self._conn:
            if not self._conn.in_transaction:
                self.lock_for_selection()
            current = self.get_item(item_id)
            receipt = self._conn.execute(
                "SELECT fingerprint,result_version FROM item_change_receipts WHERE request_key=?",
                (request,),
            ).fetchone() if request else None
            if receipt:
                if receipt[0] != fingerprint:
                    raise IdempotencyConflict("Key already used for another change")
                if receipt[1] != (current.updated_at if current else None):
                    raise IdempotencyConflict("Item changed after the original request")
                return current if updates is not None else True
            if not current:
                return None
            if version is not None and version != current.updated_at:
                raise IdempotencyConflict("Item changed. Refresh before editing it.")
            if updates is None:
                self._conn.execute("DELETE FROM items WHERE id=?", (item_id,))
                result = True
            else:
                result = self._update_item(item_id, **updates)
            if request:
                self._conn.execute(
                    "INSERT INTO item_change_receipts VALUES (?,?,?)",
                    (request, fingerprint, result.updated_at if updates is not None else None),
                )
            return result

    def update_item(self, item_id: str, **fields: Any) -> Optional[Item]:
        with self._conn:
            if not self._conn.in_transaction:
                self.lock_for_selection()
            return self._update_item(item_id, **fields)

    def _update_item(
        self,
        item_id: str,
        *,
        title: Any = _UNSET,
        item_type: Any = _UNSET,
        due_date: Any = _UNSET,
        status: Any = _UNSET,
        needs_update: Any = _UNSET,
        notes: Any = _UNSET,
    ) -> Optional[Item]:
        existing = self.get_item(item_id)
        if existing is None:
            return None

        new_title = existing.title
        if title is not _UNSET:
            clean_title = str(title).strip() if title is not None else ""
            if not clean_title:
                raise ValueError("Item title must not be empty")
            new_title = clean_title

        new_type = (
            _validate_choice(str(item_type), ITEM_TYPES, "item_type")
            if item_type is not _UNSET
            else existing.item_type
        )
        new_status = (
            _validate_choice(str(status), ITEM_STATUSES, "status")
            if status is not _UNSET
            else existing.status
        )
        if due_date is _UNSET:
            new_due = existing.due_date
        else:
            new_due = _normalize_due_date(due_date)

        if needs_update is _UNSET:
            # Automatically flag projects newly marked done unless already cleared.
            if (
                new_type in ("project", "achievement")
                and new_status == "done"
                and existing.status != "done"
            ):
                new_needs_update = True
            else:
                new_needs_update = existing.needs_update
        else:
            new_needs_update = bool(needs_update)

        new_notes = existing.notes if notes is _UNSET else (str(notes).strip() if notes else "")
        now = _utc_now_iso()

        self._conn.execute(
            """
            UPDATE items
            SET title = ?, item_type = ?, due_date = ?, status = ?,
                needs_update = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                new_type,
                new_due,
                new_status,
                int(new_needs_update),
                new_notes,
                now,
                item_id,
            ),
        )
        return self.get_item(item_id)

    def delete_item(self, item_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def list_items(
        self,
        *,
        item_type: Optional[str] = None,
        status: Optional[str] = None,
        due_before: Optional[str] = None,
        due_after: Optional[str] = None,
        needs_update: Optional[bool] = None,
        query: Optional[str] = None,
        limit: int = 100,
        today_view: bool = False,
    ) -> List[Item]:
        clauses: List[str] = []
        params: List[Any] = []

        if item_type is not None:
            clauses.append("item_type = ?")
            params.append(_validate_choice(item_type, ITEM_TYPES, "item_type"))
        if status is not None:
            clauses.append("status = ?")
            params.append(_validate_choice(status, ITEM_STATUSES, "status"))
        if due_before is not None:
            clauses.append("due_date IS NOT NULL AND due_date <= ?")
            params.append(due_before)
        if due_after is not None:
            clauses.append("due_date IS NOT NULL AND due_date >= ?")
            params.append(due_after)
        if needs_update is not None:
            clauses.append("needs_update = ?")
            params.append(int(bool(needs_update)))
        if query:
            pattern = f"%{query.strip()}%"
            clauses.append("(title LIKE ? COLLATE NOCASE OR notes LIKE ? COLLATE NOCASE)")
            params.extend([pattern, pattern])

        priority = ""
        if today_view:
            clauses.append("status != 'archived'")
            priority = "(status = 'done'), (status = 'done' AND needs_update) DESC,"
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT id, title, item_type, due_date, status, needs_update, notes, created_at, updated_at
            FROM items
            {where_sql}
            ORDER BY {priority} (due_date IS NULL) ASC, due_date ASC, created_at DESC
            LIMIT ?
        """
        params.append(max(1, min(int(limit), 1000)))
        cur = self._conn.execute(sql, params)
        return [Item.from_row(row) for row in cur.fetchall()]

    def report_items(
        self, *, item_type: Optional[str] = None, through: Optional[date] = None
    ) -> List[Item]:
        """Select eligible report rows before any display limits are applied."""
        clauses = ["status != 'archived'"]
        args = []
        if item_type:
            clauses.append("item_type = ?")
            args.append(_validate_choice(item_type, ITEM_TYPES, "item_type"))
        if through is not None:
            clauses.append("due_date IS NOT NULL AND due_date <= ?")
            args.append(through.isoformat())
        if through is not None or item_type == "task":
            clauses.append("status IN ('open','in_progress')")
        rows = self._conn.execute(
            "SELECT id,title,item_type,due_date,status,needs_update,notes,created_at,updated_at "
            "FROM items WHERE " + " AND ".join(clauses)
            + " ORDER BY (due_date IS NULL),due_date,created_at DESC,id",
            args,
        )
        return [Item.from_row(row) for row in rows]

    def upcoming_deadlines(
        self,
        *,
        within_days: int = 7,
        from_date: Optional[date] = None,
    ) -> List[Item]:
        start = from_date or date.today()
        end = start + timedelta(days=max(0, within_days))
        cur = self._conn.execute(
            """
            SELECT id, title, item_type, due_date, status, needs_update, notes, created_at, updated_at
            FROM items
            WHERE status NOT IN ('done', 'archived')
              AND due_date IS NOT NULL
              AND substr(due_date, 1, 10) >= ?
              AND substr(due_date, 1, 10) <= ?
            ORDER BY due_date ASC, created_at DESC
            """,
            (start.isoformat(), end.isoformat()),
        )
        return [Item.from_row(row) for row in cur.fetchall()]

    def pending_updates(self) -> List[Item]:
        """Return items flagged as needing a resume/portfolio update."""
        cur = self._conn.execute(
            """
            SELECT id, title, item_type, due_date, status, needs_update, notes, created_at, updated_at
            FROM items
            WHERE needs_update = 1
              AND status != 'archived'
            ORDER BY updated_at DESC
            """
        )
        return [Item.from_row(row) for row in cur.fetchall()]

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> ItemStore:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
