"""SQLite catalog isolated from Friday's tracked items and reminder queries."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from collections import defaultdict
from contextlib import nullcontext
from datetime import datetime, timezone
from typing import Iterator

from friday.hackathons.models import (
    EventAction,
    Listing,
    Match,
    Profile,
    Source,
    match_event,
)
from friday.hackathons.sources import FEEDS
from friday.tools.item_store import IdempotencyConflict, Item, ItemStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS hackathon_sources (
    source TEXT PRIMARY KEY,
    last_attempt_at TEXT NOT NULL,
    last_success_at TEXT,
    error TEXT,
    listing_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS hackathon_listings (
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    item_id TEXT,
    PRIMARY KEY (source, external_id)
);
CREATE TABLE IF NOT EXISTS hackathon_profiles (
    name TEXT PRIMARY KEY,
    preferences TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hackathon_choices (
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    ignored INTEGER NOT NULL,
    reviewed_dates TEXT,
    changed_at TEXT NOT NULL,
    PRIMARY KEY (source, external_id)
);
CREATE TABLE IF NOT EXISTS hackathon_schedule (
    id INTEGER PRIMARY KEY CHECK(id=1),
    enabled INTEGER NOT NULL,
    local_time TEXT NOT NULL,
    alerts INTEGER NOT NULL,
    last_run_day TEXT,
    last_status TEXT,
    initialized TEXT NOT NULL DEFAULT '[]',
    pending INTEGER NOT NULL DEFAULT 0,
    digest_day TEXT,
    digest TEXT,
    unread INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS hackathon_seen (
    identity TEXT PRIMARY KEY
);
"""


def _dates(row: Listing) -> str:
    return json.dumps(
        [
            row.registration_ends_at,
            row.submission_deadline,
            row.starts_at,
            row.ends_at,
            row.timezone,
        ],
        default=str,
    )


class Catalog(ItemStore):
    def __init__(self, db_path: str = "") -> None:
        super().__init__(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)

    def record_refresh(
        self, source: str, started: str, rows: list[Listing], error: str | None
    ) -> None:
        """Only publish whole source snapshots. A failed attempt keeps the last one."""
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        # A migration can publish multiple feeds and filters as one transaction.
        with nullcontext() if self._conn.in_transaction else self._conn:
            # A slower, older refresh may finish after a newer one.
            changed = self._conn.execute(
                """INSERT INTO hackathon_sources(source, last_attempt_at, error)
                   VALUES (?, ?, ?) ON CONFLICT(source) DO UPDATE SET
                   last_attempt_at=excluded.last_attempt_at, error=excluded.error
                   WHERE excluded.last_attempt_at > last_attempt_at""",
                (source, started, error),
            ).rowcount
            if not changed or error:
                return
            self._conn.executemany(
                """INSERT INTO hackathon_listings
                   (source, external_id, payload, last_seen_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(source, external_id) DO UPDATE SET
                   payload=excluded.payload, last_seen_at=excluded.last_seen_at""",
                [(source, row.external_id, row.model_dump_json(), now) for row in rows],
            )
            self._conn.execute(
                """UPDATE hackathon_sources SET last_success_at=?, listing_count=?
                   WHERE source=?""",
                (now, len(rows), source),
            )

    def sources(self) -> dict:
        status = {
            name: dict(
                last_attempt_at=None, last_success_at=None, error=None, listing_count=0
            )
            for name in FEEDS
        }
        for row in self._conn.execute("SELECT * FROM hackathon_sources"):
            status[row["source"]] = {
                key: row[key] for key in row.keys() if key != "source"
            }
        return status

    def profiles(self) -> dict[str, Profile]:
        return {
            name: Profile.model_validate_json(data)
            for name, data in self._conn.execute(
                "SELECT name, preferences FROM hackathon_profiles ORDER BY name"
            )
        }

    def save_profile(self, name: str, profile: Profile) -> None:
        with self._conn:
            self._conn.execute(
                """INSERT INTO hackathon_profiles VALUES (?, ?)
                   ON CONFLICT(name) DO UPDATE SET preferences=excluded.preferences""",
                (name, profile.model_dump_json()),
            )

    def delete_profile(self, name: str) -> bool:
        with self._conn:
            return bool(
                self._conn.execute(
                    "DELETE FROM hackathon_profiles WHERE name=?", (name,)
                ).rowcount
            )

    def _events(self) -> Iterator[dict]:
        # Source identity survives URL changes. Group only exact canonical
        # URLs for display, retaining each provider's own dates and links.
        groups: dict[str, list[tuple[Listing, sqlite3.Row]]] = defaultdict(list)
        for row in self._conn.execute(
            """SELECT l.payload, l.item_id, c.ignored, c.reviewed_dates, c.changed_at,
                      i.id, i.title, i.due_date, i.status, i.updated_at
               FROM hackathon_listings l JOIN hackathon_sources USING (source)
               LEFT JOIN hackathon_choices c USING (source, external_id)
               LEFT JOIN items i ON i.id=l.item_id AND i.item_type='hackathon'
               WHERE last_seen_at=last_success_at ORDER BY l.source, l.external_id"""
        ):
            listing = Listing.model_validate_json(row["payload"])
            groups[listing.canonical_url].append((listing, row))

        for group in groups.values():
            main = group[0][0]
            linked = next((r for _, r in group if r["id"]), None)
            # A listing can disappear for one refresh, then rejoin an event
            # the user restored while only the other source was available.
            latest = max((r for _, r in group), key=lambda r: r["changed_at"] or "")
            # A refresh with identical data must not invalidate an open form.
            revision = hashlib.sha256(
                json.dumps([tuple(r) for _, r in group]).encode()
            ).hexdigest()
            yield {
                "id": f"{main.source}:{main.external_id}",
                "title": main.title,
                "url": str(main.url),
                "listings": [listing for listing, _ in group],
                "revision": revision,
                "ignored": bool(latest["ignored"]),
                "item": {k: linked[k] for k in ("id", "title", "status", "due_date")}
                if linked
                else None,
                "dates_changed": bool(linked)
                and any(
                    r["reviewed_dates"] and r["reviewed_dates"] != _dates(listing)
                    for listing, r in group
                ),
            }

    def apply_action(self, change: EventAction) -> Item | None:
        """Resolve membership, check for edits and write both sides under one lock."""
        created = False
        with self._conn:
            self.lock_for_selection()
            event = next(
                (e for e in self._events() if e["id"] == change.event_id), None
            )
            if not event:
                raise IdempotencyConflict("Listing changed. Reload discovery.")
            linked = event["item"]
            item = self.get_item(linked["id"]) if linked else None
            hiding = change.action in ("ignore", "restore")
            ignore = change.action == "ignore"
            target = "in_progress" if change.action == "joined" else "open"
            due = change.due_date.isoformat() if change.due_date else None
            has_date = "due_date" in change.model_fields_set
            if change.revision != event["revision"]:
                # A retried write may acknowledge the same outcome, never redo it.
                if hiding and event["ignored"] == ignore:
                    return item
                if (
                    not hiding
                    and item
                    and not event["ignored"]
                    and item.status == target
                    and change.item_id in (None, item.id)
                    and (not has_date or item.due_date == due)
                ):
                    return item
                raise IdempotencyConflict("This event changed. Review it again.")

            now = datetime.now(timezone.utc).isoformat()
            if not hiding:
                if event["ignored"]:
                    raise IdempotencyConflict("Restore this event before tracking it.")
                if change.item_id:
                    if item and change.item_id != item.id:
                        raise IdempotencyConflict("This event is already linked.")
                    if (
                        not item
                        and self._conn.execute(
                            "SELECT 1 FROM hackathon_listings WHERE item_id=?",
                            (change.item_id,),
                        ).fetchone()
                    ):
                        raise IdempotencyConflict(
                            "That item is linked to another event."
                        )
                    item = self.get_item(change.item_id)
                    if not item or item.updated_at != change.item_version:
                        raise IdempotencyConflict("The selected item changed.")
                if item:
                    if item.item_type != "hackathon" or item.status not in (
                        "open",
                        "in_progress",
                    ):
                        raise IdempotencyConflict("Choose an active hackathon.")
                    item = self._update_item(
                        item.id,
                        status=target,
                        due_date=due if has_date else item.due_date,
                    )
                else:
                    item = Item(
                        id=uuid.uuid4().hex[:12],
                        title=event["title"],
                        item_type="hackathon",
                        status=target,
                        due_date=due,
                        notes=event["url"],
                        created_at=now,
                        updated_at=now,
                    )
                    self._insert_item(item)
                    created = True

            for listing in event["listings"]:
                key = (listing.source, listing.external_id)
                if not hiding:
                    updated = self._conn.execute(
                        """UPDATE hackathon_listings SET item_id=?
                           WHERE source=? AND external_id=?
                           AND (item_id=? OR NOT EXISTS (
                               SELECT 1 FROM items WHERE id=hackathon_listings.item_id
                           ))""",
                        (item.id, *key, item.id),
                    ).rowcount
                    if not updated:
                        raise IdempotencyConflict(
                            "These listings already link to different items in Today."
                        )
                self._conn.execute(
                    """INSERT INTO hackathon_choices VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(source, external_id) DO UPDATE SET
                       ignored=excluded.ignored, changed_at=excluded.changed_at,
                       reviewed_dates=COALESCE(
                           excluded.reviewed_dates, reviewed_dates)""",
                    (*key, ignore, None if hiding else _dates(listing), now),
                )
        if created:
            self._record_creation("hackathon")
        return item

    def browse(
        self,
        *,
        source: Source | None = None,
        match: Match | None = None,
        q: str = "",
        limit: int = 50,
        offset: int = 0,
        include_ignored: bool = False,
    ) -> dict:

        profiles = self.profiles()
        events = []
        for event in self._events():
            if event["ignored"] and not include_ignored:
                continue
            listings = event["listings"]
            if source and not any(row.source == source for row in listings):
                continue
            if q and not any(q.casefold() in row.title.casefold() for row in listings):
                continue
            result = match_event(listings, profiles)
            if match and match != result.match:
                continue
            events.append({**event, **result.model_dump()})
        rank = {"matched": 0, "possible": 1, "other": 2, "unfiltered": 0}
        events.sort(key=lambda e: (rank[e["match"]], e["title"].casefold(), e["id"]))
        return {
            "sources": self.sources(),
            "total": len(events),
            "events": events[offset : offset + limit],
        }
