from fastapi.testclient import TestClient
from tests.server.test_phase6_stores import friday


def test_atomic_preferences_disambiguate_and_reject_stale_edits(tmp_path):
    app, _ = friday(tmp_path / "items.db")
    url = "/v1/brief/preferences"
    with TestClient(app) as c:
        original = c.get(url).json()
        for invalid in (
            {"include": "projects", "exclude": "unknown"},
            {"include": "open tasks", "exclude": "tasks"},
            {"instruction": "don't include tasks"},
            {"instruction": "include projects or tasks"},
        ):
            assert c.post(url, json=invalid).status_code == 400
            assert c.get(url).json() == original
        edit = {
            "instruction": "without upcoming deadlines and open tasks",
            "version": original["updated_at"],
        }
        prefs = c.post(url, json=edit).json()
        assert prefs["excluded_sections"] == ["upcoming_deadlines", "open_tasks"]
        assert "deadlines_today" in prefs["included_sections"]
        assert c.post(url, json=edit).json() == prefs
        c.post(url, json={"include": "open tasks"}).raise_for_status()
        assert c.post(url, json=edit).status_code == 409
        assert "open_tasks" in c.get("/v1/brief").json()["sections"]
