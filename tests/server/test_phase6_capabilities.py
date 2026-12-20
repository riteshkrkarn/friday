import pytest
from fastapi.testclient import TestClient

from tests.memory.test_personal_capture import personal_app
from tests.server.test_phase6_reports import ask


@pytest.mark.parametrize("stream", [True, False])
def test_capabilities_are_grounded_in_setup_and_current_consent(tmp_path, stream):
    app, engine = personal_app(tmp_path)
    with TestClient(app) as client:
        snapshot = client.get("/v1/capabilities").json()
        assert snapshot["features"]["daily_chat"]
        assert [tool["name"] for tool in snapshot["chat_tools"]] == ["item_store"]
        initial = ask(client, "What can you do?", stream)
        for section in (
            "In this chat",
            "Elsewhere in Friday",
            "Needs setup",
            "Preview deadlines",
            "choose morning brief sections",
            "Daily scheduler is stopped",
            "Enable capture",
            "item_store",
        ):
            assert section in initial.text
        assert "web_search" not in initial.text
        client.patch(
            "/v1/personal-memory/settings",
            json={"capture": True, "cloud": True, "recall": True},
        ).raise_for_status()
        now = ask(client, "Show my Friday setup", stream)
        assert "Save private memories" in now.text
        assert "individually shared memories" in now.text
        assert "Enable capture" not in now.text
    engine.generate.assert_not_called()
