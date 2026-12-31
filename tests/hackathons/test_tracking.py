"""Tracking is a single, versioned write to the active Friday profile."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from friday.hackathons.catalog import Catalog
from friday.hackathons.models import EventAction, Listing
from friday.reminders.service import build_reminder_digest
from friday.server.hackathon_routes import router
from friday.tools.item_store import IdempotencyConflict, ItemStore


def seed(catalog, deadline="2027-01-12"):
    listing = Listing(
        source="devpost",
        external_id="1",
        states=["open"],
        title="Test hack",
        url="https://test.devpost.com",
        submission_deadline=deadline,
    )
    catalog.record_refresh("devpost", deadline, [listing], None)
    return catalog.browse(include_ignored=True)["events"][0]


def action(event, choice, **kwargs):
    return EventAction(
        event_id=event["id"], revision=event["revision"], action=choice, **kwargs
    )


def test_retry_and_concurrent_interest_create_one_item(tmp_path):
    path = tmp_path / "items.db"
    with Catalog(path) as catalog:
        change = action(seed(catalog), "interested", due_date="2027-01-12")

    def save(_):
        with Catalog(path) as catalog:
            return catalog.apply_action(change).id

    with ThreadPoolExecutor(3) as pool:
        assert len(set(pool.map(save, range(5)))) == 1
    with Catalog(path) as catalog:
        (item,) = catalog.list_items()
        assert item.status == "open" and item.item_type == "hackathon"
        assert item.notes == "https://test.devpost.com/"
        assert build_reminder_digest(catalog, today=date(2027, 1, 11)).upcoming == [
            item
        ]
        event = catalog.browse()["events"][0]
        joined = catalog.apply_action(action(event, "joined", due_date=None))
        assert joined.id == item.id and joined.status == "in_progress"
        assert joined.due_date is None
        with pytest.raises(IdempotencyConflict):
            catalog.apply_action(change)
        assert catalog.list_items() == [joined]


def test_rollback_if_link_fails(tmp_path):
    with Catalog(tmp_path / "items.db") as catalog:
        event = seed(catalog)
        catalog._conn.execute(
            """CREATE TRIGGER abort_link BEFORE UPDATE OF item_id ON hackathon_listings
               BEGIN SELECT RAISE(ABORT, 'failed link'); END"""
        )
        with pytest.raises(sqlite3.IntegrityError):
            catalog.apply_action(action(event, "joined"))
        assert catalog.list_items() == []


def test_shared_url_keeps_one_choice_and_one_item_across_sources(tmp_path):
    with Catalog(tmp_path / "items.db") as catalog:
        seed(catalog)
        alias = Listing(
            source="devfolio",
            external_id="2",
            states=["live"],
            title="Another title",
            url="https://test.devpost.com/?utm_source=other",
        )
        catalog.record_refresh("devfolio", "2027-01-01", [alias], None)
        (event,) = catalog.browse()["events"]
        saved = catalog.apply_action(action(event, "interested"))
        catalog.apply_action(action(catalog.browse()["events"][0], "ignore"))
        catalog.record_refresh("devfolio", "2027-01-02", [], None)
        assert catalog.browse()["total"] == 0
        (remaining,) = catalog.browse(include_ignored=True)["events"]
        assert remaining["item"]["id"] == saved.id
        catalog.apply_action(action(remaining, "restore"))
        catalog.record_refresh("devfolio", "2027-01-03", [alias], None)
        assert catalog.browse()["total"] == 1


def test_link_preserves_notes_and_edits_and_flags_changed_dates(tmp_path):
    with Catalog(tmp_path / "items.db") as catalog:
        event = seed(catalog)
        original = catalog.add_item(
            "My hack", "hackathon", notes="Team A", due_date="2027-01-09"
        )
        item = catalog.apply_action(
            action(
                event, "joined", item_id=original.id, item_version=original.updated_at
            )
        )
        assert item.id == original.id and item.status == "in_progress"
        assert item.title == original.title and item.notes == original.notes
        assert item.due_date == original.due_date
        assert not catalog.browse()["events"][0]["dates_changed"]
        updated = seed(catalog, "2027-01-15")
        assert updated["dates_changed"] and updated["item"]["id"] == item.id
        assert catalog.get_item(item.id) == item
        stale = action(updated, "joined", due_date="2027-01-15")
        catalog.update_item(item.id, due_date="2027-01-17")
        with pytest.raises(IdempotencyConflict):
            catalog.apply_action(stale)
        catalog.delete_item(item.id)
        with pytest.raises(IdempotencyConflict):
            catalog.apply_action(stale)
        assert seed(catalog, "2027-01-18")["item"] is None
        assert catalog.list_items() == []


def test_ignore_restore_and_deleted_request_through_api(tmp_path):
    app = FastAPI()
    app.include_router(router)
    path = app.state.friday_items_path = str(tmp_path / "items.db")
    base = "/v1/hackathons"
    with TestClient(app) as client, Catalog(path) as catalog:

        def post(event, choice):
            return client.post(
                base + "/actions",
                json={
                    "event_id": event["id"],
                    "revision": event["revision"],
                    "action": choice,
                },
            )

        event = seed(catalog)
        assert post(event, "ignore").status_code == 200
        assert catalog.list_items() == []
        seed(catalog, "2027-01-13")
        assert client.get(base).json()["total"] == 0
        hidden = client.get(base + "?include_ignored=true").json()["events"][0]
        assert hidden["ignored"]
        assert post(hidden, "restore").is_success
        restored = client.get(base).json()["events"][0]
        assert post(event, "ignore").status_code == 409
        item = post(restored, "joined").json()["item"]
        assert item["due_date"] is None and item["status"] == "in_progress"
        assert post(client.get(base).json()["events"][0], "ignore").is_success
        with ItemStore(path) as items:
            assert items.get_item(item["id"]).to_dict() == item
