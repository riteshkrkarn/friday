from datetime import date

from fastapi.testclient import TestClient

from tests.server.test_phase6_stores import friday

ROOT = "/v1/repetitions"
URL = ROOT + "/assistance"


def test_feed_and_settings_scoped_to_app_and_quiet_hours(tmp_path):
    with (
        TestClient(friday(tmp_path / "a.db")[0]) as client,
        TestClient(friday(tmp_path / "b.db")[0]) as other,
    ):
        first = client.get(URL).json()
        assert first["settings"]["version"] == 0
        assert not first["scheduler_running"] and not first["activity"]
        assert not first["suggestions"]
        version = {"version": 0}
        for invalid in (
            {"typo": True},
            {"quiet_start": "00:10"},
            {"learning": "false"},
        ):
            assert client.patch(URL, json={**version, **invalid}).status_code == 422
        patch = {"version": 0, "learning": False, "horizon_days": 0}
        assert client.patch(URL, json=patch).json()["version"] == 1
        assert client.patch(URL, json=patch).status_code == 409
        event = {"action_key": "chat:morning_brief", "label": "brief"}
        assert not client.post(ROOT + "/track", json=event).json()["recorded"]
        for _ in range(3):
            client.post(
                "/v1/items",
                json={
                    "title": "Private",
                    "item_type": "task",
                    "due_date": date.today().isoformat(),
                },
            ).raise_for_status()
        view = client.get(URL).json()
        assert len(view["suggestions"]) == 3
        summary = client.get(URL + "?summary=true").json()
        assert summary == {"count": 3, "day": view["day"]}
        assert not client.get(ROOT + "/rules").json()["rules"]
        assert "Private" not in other.get(URL).text
        assert other.get(URL).json()["settings"]["learning"]
        card = view["suggestions"][0]
        url = ROOT + "/suggestions/" + card["id"] + "/respond"
        body = {"decision": "dismiss", "day": view["day"]}
        assert client.post(url, json={**body, "decision": "accept"}).status_code == 422
        assert other.post(url, json=body).status_code == 409
        assert client.post(url, json=body).json()["id"] == card["id"]
        assert len(client.get(URL).json()["suggestions"]) == 2
        assert client.get("/v1/items").json()["count"] == 3
        client.patch(URL, json={"version": 1, "suggestions": False}).raise_for_status()
        assert not client.get(URL).json()["suggestions"]
        assert client.get(URL + "?summary=true").json()["count"] == 0


def test_schedule_api_conflict_and_reject(tmp_path):
    with TestClient(friday(tmp_path / "app.db")[0]) as c:
        for _ in range(3):
            c.post(
                "/v1/items", json={"title": "A", "item_type": "project"}
            ).raise_for_status()
        (rule,) = c.get(ROOT + "/rules").json()["rules"]
        url = ROOT + "/rules/" + rule["id"] + "/decide"
        patch = {
            "decision": "change",
            "version": rule["created_at"],
            "updated_schedule": "30 12 * * 3",
        }
        changed = c.post(url, json=patch).json()
        assert changed["supported"] and changed["confirmed"]
        assert not c.get(URL).json()["suggestions"]
        assert c.post(
            url, json={"decision": "reject", "version": changed["decided_at"]}
        ).is_success
        assert c.post(url, json=patch).status_code == 409
        assert c.post(url, json={"decision": "accept"}).status_code == 409


def test_legacy_accept_cannot_race_a_rejection(tmp_path, monkeypatch):
    from openjarvis.learning.repetition import RepetitionStore

    path = tmp_path / "race.db"
    with TestClient(friday(path)[0]) as c:
        for _ in range(3):
            c.post(
                "/v1/items", json={"title": "Lab", "item_type": "task"}
            ).raise_for_status()
        (rule,) = c.get(ROOT + "/rules").json()["rules"]
        url = ROOT + "/rules/" + rule["id"] + "/decide"
        original = RepetitionStore.decide_rule

        def interleave(store, rule_id, decision, **kwargs):
            with RepetitionStore(str(path)) as other:
                original(other, rule_id, "reject")
            return original(store, rule_id, decision, **kwargs)

        monkeypatch.setattr(RepetitionStore, "decide_rule", interleave)
        assert c.post(url, json={"decision": "accept"}).status_code == 409
        assert c.get(ROOT + "/rules").json()["rules"][0]["status"] == "rejected"
