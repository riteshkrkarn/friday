"""Opt-in smoke test against real feeds. Uses a temporary Friday profile."""

import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from friday.server.hackathon_routes import router


@pytest.mark.skipif(
    os.getenv("FRIDAY_LIVE_HACKATHONS") != "1", reason="requires public network access"
)
def test_live_hackathons(tmp_path):
    app = FastAPI()
    app.state.friday_items_path = str(tmp_path / "items.db")
    app.include_router(router)
    with TestClient(app) as client:
        previous = {}
        for _ in range(2):
            response = client.post("/v1/hackathons/refresh")
            assert response.status_code == 200, response.text
            report = response.json()
            assert report["status"] == "ok", report
            for name in ("devpost", "devfolio"):
                status = report["sources"][name]
                assert status["last_success_at"] and status["listing_count"] > 0
                events = []
                while True:
                    page = client.get(
                        "/v1/hackathons",
                        params={"source": name, "limit": 200, "offset": len(events)},
                    ).json()
                    assert page["events"]
                    events.extend(page["events"])
                    if len(events) >= page["total"]:
                        break
                listings = [
                    row
                    for event in events
                    for row in event["listings"]
                    if row["source"] == name
                ]
                ids = {row["external_id"] for row in listings}
                assert len(ids) == len(listings) == status["listing_count"]
                if name in previous:
                    assert ids & previous[name]
                previous[name] = ids
                assert all(row["url"].startswith("https://") for row in listings)
                now = datetime.now(timezone.utc)
                if name == "devpost":
                    assert any(
                        row["submission_deadline"]
                        and row["submission_deadline"]
                        >= (now - timedelta(days=1)).date().isoformat()
                        for row in listings
                    )
                else:
                    assert any(
                        row["registration_ends_at"]
                        and datetime.fromisoformat(row["registration_ends_at"]) > now
                        for row in listings
                    )
                print(name, status, "sample", listings[0]["url"])
