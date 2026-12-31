"""Verify discovery through the same routes used by Today, Chat and reminders."""

from datetime import date, datetime, timezone
from threading import Event

from fastapi.testclient import TestClient
from tests.hackathons.test_discovery import Feeds, devpost_row
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday

from friday.hackathons.automation import Schedule, save_schedule, schedule_status
from friday.hackathons.catalog import Catalog
from friday.hackathons.models import Profile
from friday.server import hackathon_routes

BASE = "/v1/hackathons"


def test_track_join_disable_restart_and_delete(tmp_path, monkeypatch):
    path = tmp_path / "items.db"
    feeds = Feeds()
    monkeypatch.setattr(hackathon_routes, "refresh", feeds.sync)
    app, engine = friday(path)
    due = date.today().isoformat()

    def event(client):
        return client.get(BASE + "?q=Web%20Challenge%201").json()["events"][0]

    def action(listing, choice):
        return {
            "event_id": listing["id"],
            "revision": listing["revision"],
            "action": choice,
            "due_date": due,
        }

    def check_daily(client, item):
        assert client.get("/v1/items?today_view=true").json()["items"] == [item]
        brief = client.get("/v1/brief").json()
        assert brief["sections"]["deadlines_today"] == [item]
        assert brief["sections"]["hackathons"] == [item]
        preview = client.get("/v1/reminders/preview").json()
        assert preview["upcoming"] == [item]
        assert preview["overdue"] == []
        assert "Web Challenge 2" not in preview["body"] + brief["text"]
        assert client.get("/v1/reminders/notifications").json()["count"] == 0

    with TestClient(app) as client:
        client.post(
            "/v1/brief/preferences", json={"include": "hackathons"}
        ).raise_for_status()
        client.put(
            BASE + "/profiles/Online", json={"modes": ["remote"]}
        ).raise_for_status()
        assert client.post(BASE + "/refresh").json()["status"] == "ok"
        assert not client.get("/v1/reminders/preview").json()["has_items"]
        assert not client.get("/v1/brief").json()["sections"]["hackathons"]
        initial = event(client)
        interested = client.post(
            BASE + "/actions", json=action(initial, "interested")
        ).json()["item"]
        assert interested["status"] == "open"
        check_daily(client, interested)
        request = action(event(client), "joined")
        joined = client.post(BASE + "/actions", json=request).json()["item"]
        assert joined["id"] == interested["id"] and joined["status"] == "in_progress"
        check_daily(client, joined)
        result = ask(client, "Show my hackathon matches and reminder preview")
        assert "https://web-1.devpost.com/" in result.text
        assert "Preview only" in result.text
        # A disappearing listing and disabled automation must not remove a deadline.
        feeds.devpost = [devpost_row(2)]
        client.post(BASE + "/refresh").raise_for_status()
        client.put(BASE + "/schedule", json={"enabled": False}).raise_for_status()
        client.delete(BASE + "/profiles/Online").raise_for_status()
        assert client.get(BASE + "?q=Web%20Challenge%201").json()["total"] == 0
    engine.generate.assert_not_called()

    with TestClient(friday(path)[0]) as client:
        check_daily(client, joined)
        feeds.devpost.append(devpost_row(1))
        client.post(BASE + "/refresh").raise_for_status()
        assert event(client)["item"]["id"] == joined["id"]
        client.delete("/v1/items/" + joined["id"]).raise_for_status()
        client.post(BASE + "/refresh").raise_for_status()
        assert event(client)["item"] is None
        assert client.post(BASE + "/actions", json=request).status_code == 409
        assert not client.get("/v1/items?today_view=true").json()["items"]
        assert not client.get("/v1/brief").json()["sections"]["hackathons"]
        assert not client.get("/v1/reminders/preview").json()["has_items"]


def test_restart_delivers_one_summary_and_never_repeats_read_events(tmp_path):
    path = tmp_path / "items.db"
    feeds = Feeds()
    with Catalog(str(path)) as catalog:
        catalog.save_profile("AI", Profile(topics=["AI"]))
        save_schedule(catalog._conn, Schedule(enabled=True, alerts=True))

    def restart(day):
        app, _ = friday(path)
        worker = app.state.hackathon_scheduler
        worker.clock = lambda: datetime(2026, 12, day, 13, tzinfo=timezone.utc)
        finished = Event()

        def refresh(catalog):
            result = feeds.sync(catalog)
            finished.set()
            return result

        worker.runner = refresh
        with TestClient(app):
            assert finished.wait(5)
        return schedule_status(str(path))["summary"]

    assert restart(1) is None
    feeds.devpost.extend([devpost_row(3), devpost_row(4)])
    new = restart(2)
    assert {e["id"] for e in new["events"]} == {"devpost:3", "devpost:4"}
    app, _ = friday(path)
    worker = app.state.hackathon_scheduler
    worker.clock = lambda: datetime(2026, 12, 2, 16, tzinfo=timezone.utc)
    worker.runner = feeds.sync
    with TestClient(app) as client:
        client.post(BASE + "/schedule/read?day=" + new["day"]).raise_for_status()
    assert restart(3) == {**new, "unread": False}
