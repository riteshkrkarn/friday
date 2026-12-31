"""Discovery fixtures have no live network, model calls or reminder delivery."""

import sqlite3
from datetime import date
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from friday.hackathons.catalog import Catalog
from friday.hackathons.discovery import refresh
from friday.hackathons.models import Listing, Profile, match_event
from friday.hackathons.sources import submission_period
from friday.server import hackathon_routes
from friday.tools.item_store import ItemStore


@pytest.mark.parametrize(
    "period,start,end",
    [
        ("Nov 11, 2026 - Jan 11, 2027", "2026-11-11", "2027-01-11"),
        ("Jan 25 - Feb 11, 2027", "2027-01-25", "2027-02-11"),
        ("Dec 02 - 31, 2026", "2026-12-02", "2026-12-31"),
        ("Dec 31, 2026", "2026-12-31", "2026-12-31"),
        ("Dec 27 – Jan 03, 2027", "2026-12-27", "2027-01-03"),
    ],
)
def test_submission_dates(period, start, end):
    assert submission_period(period) == (
        date.fromisoformat(start),
        date.fromisoformat(end),
    )


@pytest.mark.parametrize("period", ["", "TBA", "Feb 30, 2027", "Mar 10 - 01, 2026"])
def test_unknown_or_invalid_submission_dates(period):
    assert submission_period(period) == (None, None)


def devpost_row(key):
    return {
        "id": key,
        "title": f"Web Challenge {key}",
        "url": f"https://web-{key}.devpost.com/",
        "open_state": "open",
        "themes": [{"name": "Machine Learning/AI"}],
        "displayed_location": {"icon": "globe", "location": "Online"},
        "submission_period_dates": "Dec 01, 2026 - Jan 12, 2027",
    }


def devfolio_row(key):
    return {
        "uuid": str(key),
        "name": f"Build {key}",
        "slug": "old-slug",
        "hackathon_setting": {"subdomain": f"build-{key}"},
        "is_online": False,
        "timezone": "Asia/Calcutta",
        "location": "Goa, India",
        "starts_at": "2027-01-16T03:30:00.000Z",
        "ends_at": "2027-01-17T09:00:00.000Z",
        "themes": [{"name": "No Restrictions"}],
        "participants_details": [{"username": "must-not-store"}],
    }


@pytest.mark.parametrize(
    "location,mode",
    [
        ("Santa Clara Convention Center + Online", "hybrid"),
        ("Meadowlands and Online", "hybrid"),
        ("Hybrid: Las Vegas", "hybrid"),
        ("Online / In person", "hybrid"),
        ("Global Online virtual online ", "remote"),
        ("MSU - STEM Building", "in_person"),
        ("", None),
    ],
)
def test_devpost_venue_and_format_are_distinct(tmp_path, location, mode):
    feeds = Feeds()
    row = devpost_row(1)
    row["displayed_location"] = {"location": location, "icon": "map-marker"}
    feeds.devpost = [row]
    with Catalog(tmp_path / "items.db") as catalog:
        catalog.save_profile("local", Profile(modes=["in_person"]))
        assert feeds.sync(catalog)["status"] == "ok"
        event = catalog.browse(source="devpost")["events"][0]
        assert event["listings"][0].mode == mode
        assert (event["match"] == "matched") == (mode == "in_person")


class Feeds:
    def __init__(self):
        self.devpost = [devpost_row(1), devpost_row(2)]
        event = devfolio_row(1)
        second = devfolio_row(2)
        second["hackathon_setting"]["reg_ends_at"] = "2026-12-31T18:29:00.000Z"
        second["themes"] = [{"name": "AI"}]
        self.devfolio = {
            "application_open": [event, second],
            "upcoming": [],
            "live": [event],
        }
        self.bad_page = False
        self.timeout = False

    def respond(self, request):
        params = request.url.params
        page = int(params["page"])
        if request.url.host == "devpost.com":
            assert sorted(params.get_list("status[]")) == ["open", "upcoming"]
            if self.bad_page and page == 2:
                return httpx.Response(503)
            return httpx.Response(
                200,
                json={
                    "meta": {"total_count": len(self.devpost), "per_page": 1},
                    "hackathons": self.devpost[page - 1 : page],
                },
            )
        assert request.url.host == "api.devfolio.co"
        if self.timeout:
            raise httpx.ReadTimeout("upstream transport details")
        rows = self.devfolio[params["filter"]]
        return httpx.Response(
            200,
            json={
                "count": len(rows),
                "pages": len(rows),
                "result": rows[page - 1 : page],
            },
        )

    def sync(self, catalog):
        return refresh(catalog, transport=httpx.MockTransport(self.respond))


def test_pagination_dates_privacy_and_repeat_refresh(tmp_path):
    path = tmp_path / "items.db"
    feeds = Feeds()
    with ItemStore(str(path)) as items:
        saved = items.add_item(title="Personal", item_type="hackathon")
    with Catalog(path) as catalog:
        assert catalog.browse()["total"] == 0
        result = feeds.sync(catalog)
        assert result["status"] == "ok"
        assert [s["listing_count"] for s in result["sources"].values()] == [2, 2]
        events = catalog.browse()["events"]
        rows = {e["id"]: e["listings"][0] for e in events}
        assert rows["devpost:1"].submission_deadline == date(2027, 1, 12)
        assert rows["devpost:1"].registration_ends_at is None
        assert rows["devpost:1"].starts_at is None
        first = rows["devfolio:1"]
        assert str(first.url) == "https://build-1.devfolio.co/"
        assert first.states == ["application_open", "live"]
        assert first.starts_at and first.registration_ends_at is None
        assert first.timezone == "Asia/Calcutta" and first.topics == []
        assert rows["devfolio:2"].registration_ends_at.isoformat() == (
            "2026-12-31T18:29:00+00:00"
        )
        assert rows["devfolio:2"].topics == ["AI"]

    feeds.devpost[0]["title"] = "Renamed"
    feeds.devpost[0]["url"] = "https://renamed.devpost.com/"
    with Catalog(path) as catalog:
        assert feeds.sync(catalog)["status"] == "ok"
        assert catalog.browse()["total"] == 4
        assert catalog.browse(q="renamed")["events"][0]["id"] == "devpost:1"
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT payload FROM hackathon_listings").fetchall()
        assert len(rows) == 4 and "must-not-store" not in str(rows)
    with ItemStore(str(path)) as items:
        assert items.list_items() == [saved]


def test_source_failure_preserves_snapshot_and_success_retires_old_rows(tmp_path):
    feeds = Feeds()
    with Catalog(tmp_path / "items.db") as catalog:
        original = feeds.sync(catalog)["sources"]["devpost"]
        feeds.devpost[0]["title"] = "Incomplete change"
        feeds.bad_page = True
        feeds.devfolio["application_open"][1]["name"] = "Updated"
        result = feeds.sync(catalog)
        assert result["status"] == "partial"
        failed = result["sources"]["devpost"]
        assert failed["last_success_at"] == original["last_success_at"]
        assert failed["error"] == "HTTP 503"
        assert catalog.browse(q="Updated")["total"] == 1
        assert catalog.browse(q="Incomplete")["total"] == 0
        feeds.timeout = True
        feeds.devpost.clear()
        assert feeds.sync(catalog)["status"] == "failed"
        assert catalog.browse()["total"] == 4
        feeds.devpost = [devpost_row(3)]
        feeds.timeout = False
        assert feeds.sync(catalog)["status"] == "ok"
        assert catalog.browse(source="devpost")["total"] == 1
        assert catalog.browse(q="Web Challenge 3")["total"] == 1


def test_truncated_and_malformed_responses_cannot_replace_cache(tmp_path):
    def broken(request):
        if request.url.host == "devpost.com":
            return httpx.Response(
                200,
                json={
                    "meta": {"total_count": 3, "per_page": 40},
                    "hackathons": [devpost_row(9)],
                },
            )
        return httpx.Response(200, content=b"invalid JSON")

    with Catalog(tmp_path / "items.db") as catalog:
        Feeds().sync(catalog)
        before = catalog.browse()["events"]
        report = refresh(catalog, transport=httpx.MockTransport(broken))
        assert report["status"] == "failed"
        assert report["sources"]["devpost"]["error"] == "Incomplete Devpost page"
        assert report["sources"]["devfolio"]["error"] == "Unexpected feed format"
        assert catalog.browse()["events"] == before


def test_older_refresh_cannot_undo_newer_results_or_clear_item_links(tmp_path):
    path = tmp_path / "items.db"
    with Catalog(path) as catalog:
        feeds = Feeds()
        feeds.sync(catalog)
        with sqlite3.connect(path) as db:
            db.execute(
                "UPDATE hackathon_listings SET item_id='saved' "
                "WHERE source='devpost' AND external_id='1'"
            )
        feeds.devpost[0]["themes"] = [{"name": "Design"}]
        catalog.save_profile("design", Profile(topics=["Design"]))
        assert catalog.browse(match="matched")["total"] == 0
        feeds.sync(catalog)
        assert catalog.browse(match="matched")["total"] == 1
        catalog.record_refresh("devpost", "2000-01-01T00:00:00+00:00", [], "timeout")
        assert catalog.sources()["devpost"]["error"] is None
        with sqlite3.connect(path) as db:
            assert db.execute(
                "SELECT item_id FROM hackathon_listings "
                "WHERE source='devpost' AND external_id='1'"
            ).fetchone() == ("saved",)


def test_canonical_links_across_feeds_preserve_provenance(tmp_path):
    feeds = Feeds()
    feeds.devpost[0]["url"] = "https://BUILD-1.devfolio.co?utm_source=test#register"
    feeds.devpost[1]["url"] = "https://build-1.devfolio.co/?edition=next"
    feeds.devpost[1]["title"] = "Build 1"
    with Catalog(tmp_path / "items.db") as catalog:
        feeds.sync(catalog)
        result = catalog.browse()
        assert result["total"] == 3
        (merged,) = [e for e in result["events"] if len(e["listings"]) == 2]
        assert {row.source for row in merged["listings"]} == {"devpost", "devfolio"}
        assert catalog.browse(source="devpost")["total"] == 2


def test_match_requires_evidence_and_prefers_complete_profiles():
    row = Listing(
        source="devfolio",
        external_id="x",
        states=["upcoming"],
        title="Chair Challenge",
        url="https://demo.devfolio.co/",
        mode="in_person",
        location="Goa, India",
    )
    profiles = {
        "a": Profile(modes=["remote", "in_person"], locations=["india"], topics=["AI"])
    }
    result = match_event([row], profiles)
    assert result.match == "possible" and result.missing == ["topic"]
    profiles["b"] = Profile(keywords=["AI"])
    assert match_event([row], profiles).match == "possible"  # chair is not AI
    profiles["b"] = Profile(keywords=["Challenge"])
    assert match_event([row], profiles).profile == "b"
    row.topics = ["Machine Learning/AI"]
    result = match_event([row], profiles)
    assert result.profile == "a" and "topic: AI" in result.reasons
    profiles["b"].enabled = False
    row.location = "Indiana"
    assert match_event([row], profiles).match == "other"


def test_friday_routes_use_active_profile_and_match_without_refetch(
    tmp_path, monkeypatch
):
    from friday.core.config import JarvisConfig
    from friday.server.app import create_app

    config = JarvisConfig()
    config.capture.enabled = config.reminders.enabled = False
    config.analytics.enabled = config.traces.enabled = False
    app = create_app(Mock(), "test", config=config, api_key="test-key")
    app.state.friday_items_path = str(tmp_path / "active.db")
    feeds = Feeds()
    sync = Mock(side_effect=feeds.sync)
    monkeypatch.setattr(hackathon_routes, "refresh", sync)
    base = "/v1/hackathons"
    profile = base + "/profiles/student"
    client = TestClient(app)
    assert client.get(base).status_code == 401
    client.headers["Authorization"] = "Bearer test-key"
    assert client.get("/v1/capabilities").json()["features"]["hackathon_discovery"]
    assert client.post(base + "/refresh").json()["status"] == "ok"
    assert client.get(base + "?match=unfiltered").json()["total"] == 4
    assert client.put(profile, json={"topics": ["AI"]}).is_success
    assert client.get(base + "/profiles").json()["student"]["topics"] == ["AI"]
    assert client.get(base + "?match=matched").json()["total"] == 3
    assert client.get(base + "?match=possible").json()["total"] == 1
    assert client.put(profile, json={"modes": ["remote"]}).is_success
    page = client.get(base + "?match=matched&limit=1&offset=1").json()
    assert page["total"] == 2 and len(page["events"]) == 1
    assert page["events"][0]["listings"][0]["mode"] == "remote"
    assert client.put(profile, json={"modes": ["invalid"]}).status_code == 422
    assert client.delete(profile).status_code == 204
    assert client.get(base + "?match=unfiltered").json()["total"] == 4
    sync.assert_called_once()
    assert client.get("/v1/items").json()["items"] == []
    with Catalog(tmp_path / "active.db") as catalog:
        assert catalog.browse()["total"] == 4
    feeds.timeout = feeds.bad_page = True
    assert client.post(base + "/refresh").status_code == 502
    assert client.get(base).json()["total"] == 4
    client.close()
