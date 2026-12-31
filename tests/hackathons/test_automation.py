"""Daily discovery and Chat use the active profile, with no real network or sends."""

from datetime import datetime, timezone
from threading import Event
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from tests.hackathons.test_discovery import Feeds, devpost_row
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday

from friday.agents.daily import reports_for
from friday.hackathons.automation import (
    DiscoveryScheduler,
    Schedule,
    mark_read,
    refresh_lock,
    save_schedule,
    schedule_status,
)
from friday.hackathons.catalog import Catalog
from friday.hackathons.models import EventAction, Profile
from friday.learning.assistance import update_preferences


def at(day, hour=10):
    return datetime(2026, 12, day, hour, tzinfo=timezone.utc)


@pytest.fixture
def catalog(tmp_path):
    with Catalog(str(tmp_path / "items.db")) as catalog:
        catalog.save_profile("AI", Profile(topics=["AI"]))
        save_schedule(catalog._conn, Schedule(enabled=True, alerts=True))
        yield catalog


def run(catalog, feeds, day, hour=10):
    # Recreate the worker on each call to exercise restart behavior.
    worker = DiscoveryScheduler(
        catalog._db_path, runner=feeds.sync, clock=lambda: at(day, hour)
    )
    worker.check()
    return schedule_status(catalog._db_path)


def test_catch_up_and_deduplicate_per_source_and_event(catalog):
    feeds = Feeds()
    feeds.bad_page = True
    assert run(catalog, feeds, 1, 7)["last_run_day"] is None
    first = run(catalog, feeds, 1, 19)
    assert first["summary"] is None and first["last_status"] == "partial"
    feeds.bad_page = False
    assert run(catalog, feeds, 1, 20) == first
    # Devpost's recovered feed gets its own silent baseline.
    assert run(catalog, feeds, 2)["summary"] is None
    feeds.devpost.append(devpost_row(3))
    summary = run(catalog, feeds, 3)["summary"]
    assert summary["unread"] and [e["id"] for e in summary["events"]] == ["devpost:3"]
    mark_read(catalog._conn, at(2).date().isoformat())
    assert run(catalog, feeds, 3)["summary"]["unread"]
    mark_read(catalog._conn, summary["day"])
    feeds.devpost[2]["url"] = "https://changed.devpost.com"
    assert not run(catalog, feeds, 4)["summary"]["unread"]
    # New provider ID for the same canonical URL must not alert again.
    feeds.devpost[2]["id"] = 4
    assert run(catalog, feeds, 5)["summary"]["day"] == summary["day"]
    assert catalog.list_items() == []


def test_quiet_and_paused_alerts_recheck_current_choices(catalog):
    feeds = Feeds()
    update_preferences(catalog._conn, 0, quiet_start="22:00", quiet_end="09:00")
    run(catalog, feeds, 1)
    feeds.devpost.extend([devpost_row(i) for i in range(3, 7)])
    feeds.devpost[-1]["submission_period_dates"] = "Nov 01 - Nov 30, 2026"
    assert run(catalog, feeds, 2, 8)["summary"] is None
    for index, action in [(3, "interested"), (4, "ignore")]:
        event = catalog.browse(q=f"Web Challenge {index}")["events"][0]
        catalog.apply_action(
            EventAction(event_id=event["id"], revision=event["revision"], action=action)
        )
    update_preferences(catalog._conn, 1, pause_reminders=True)
    assert run(catalog, feeds, 2, 11)["summary"] is None
    update_preferences(catalog._conn, 2, pause_reminders=False)
    events = run(catalog, feeds, 2, 13)["summary"]["events"]
    assert [event["id"] for event in events] == ["devpost:5"]
    assert len(catalog.list_items()) == 1
    save_schedule(catalog._conn, Schedule(enabled=True, alerts=False))
    feeds.devpost.append(devpost_row(7))
    assert run(catalog, feeds, 3)["summary"] is None
    save_schedule(catalog._conn, Schedule(enabled=True, alerts=True))
    assert run(catalog, feeds, 4)["summary"] is None


def test_schedule_api_validation_and_manual_overlap(tmp_path):
    path = tmp_path / "custom.db"
    app, _ = friday(path)
    scheduler = app.state.hackathon_scheduler
    scheduler.start = Mock()
    url = "/v1/hackathons/schedule"
    with TestClient(app) as c:
        status = c.get(url).json()
        assert not status["enabled"] and not status["alerts"]
        assert not path.exists()
        scheduler.start.assert_not_called()
        for body in ({"local_time": "25:61"}, {"alerts": True}, {"enabled": "yes"}):
            assert c.put(url, json=body).status_code == 422
        assert c.put(url, json={"enabled": True, "local_time": "12:30"}).json()[
            "enabled"
        ]
        scheduler.start.assert_called_once()
        scheduler.runner = Mock()
        scheduler.clock = lambda: at(1, 15)
        with Catalog(path) as catalog, refresh_lock(catalog):
            assert c.post("/v1/hackathons/refresh").status_code == 409
            scheduler.check()
        scheduler.runner.assert_not_called()
        assert c.put(url, json={"enabled": False}).status_code == 200
        scheduler.check()
        scheduler.runner.assert_not_called()


def test_server_starts_enabled_worker_independently_of_reminders(catalog):
    app, _ = friday(catalog._db_path)
    scheduler = app.state.hackathon_scheduler
    ran = Event()

    def sync(db):
        result = Feeds().sync(db)
        ran.set()
        return result

    scheduler.runner = sync
    scheduler.clock = lambda: at(1, 13)
    with TestClient(app):
        assert app.state.friday_reminder_scheduler is None
        assert ran.wait(5)
    assert schedule_status(catalog._db_path)["last_status"] == "ok"


@pytest.mark.parametrize("stream", [True, False])
def test_chat_reads_current_filters_and_alerts_without_public_research(catalog, stream):
    feeds = Feeds()
    run(catalog, feeds, 1)
    feeds.devpost.append(devpost_row(3))
    run(catalog, feeds, 2)
    app, engine = friday(catalog._db_path)
    app.state.hackathon_scheduler.clock = lambda: at(2)
    app.state.hackathon_scheduler.runner = Mock()
    with TestClient(app) as c:
        result = ask(c, "Show my hackathon matches", stream).text
        assert "https://web-3.devpost.com/" in result
        assert "https://build-2.devfolio.co/" in result
        assert "https://build-1.devfolio.co/" not in result
        result = ask(c, "Show possible hackathon matches", stream).text
        assert "https://build-1.devfolio.co/" in result
        result = ask(c, "What are my new hackathon matches?", stream).text
        assert "Web Challenge 3" in result and "Web Challenge 1" not in result
        status = c.post("/v1/hackathons/schedule/read?day=2026-12-02").json()
        assert not status["summary"]["unread"]
        catalog.save_profile("AI", Profile(enabled=False))
        assert "enable a saved filter" in ask(c, "Show my hackathon matches").text
        assert c.get("/v1/reminders/notifications").json()["count"] == 0
    engine.generate.assert_not_called()
    app.state.hackathon_scheduler.runner.assert_not_called()
    assert not reports_for("Find public hackathons in India")
    assert not reports_for("Show my hackathon matches and join them")
    assert not reports_for("Don't show my hackathon matches")
