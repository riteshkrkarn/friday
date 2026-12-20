from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from openjarvis.server.capabilities import capability_snapshot
from tests.server.test_phase6_reports import ask
from tests.server.test_phase6_stores import friday
from tests.server.test_research_checkpoint import _app


def test_discovery_reports_only_wired_specialists(tmp_path):
    app, engine = friday(tmp_path / "items.db")
    with TestClient(app) as c:
        catalog = c.get("/v1/capabilities").json()["specialists"]
        assert set(catalog) == {"workload", "planner", "portfolio"}
        content = ask(c, "What can you do?").text
        assert "Plan my week" in content and "read-only" in content
        assert "Compare these opportunities" not in content
        assert not capability_snapshot(app, use_agent=False)["specialists"]
    engine.generate.assert_not_called()


def test_research_access_requires_native_session_and_known_tools(tmp_path, monkeypatch):
    engine = MagicMock(engine_id="mock")
    app = _app(str(tmp_path / "db"), engine, 10)
    with TestClient(app) as c:
        data = c.get("/v1/capabilities").json()
        assert data["specialists"]["research"]["max_sources"] == 3
        answer = ask(c, "Show my Friday setup").text
        assert "Compare these opportunities" in answer
        assert "page excerpts" in answer
        monkeypatch.setattr(app.state.agent, "_can_direct_lookup", lambda: False)
        assert c.get("/v1/capabilities").json()["specialists"] == {}
    engine.generate.assert_not_called()
